"""Single entry point: python run.py <command>

Commands (BUILD_SPEC section 8):
  dry-run                      show what would be sent, and the estimated cost; no API calls
  precheck                     knowledge pre-check, once per tested model
  pilot                        1 run per condition, both judges, repeat judging, report; then stops
  run --experiment <name>      the full run (resumable)
  judge --experiment <name>    (re)run judging only, for existing transcripts
  report --experiment <name>   rebuild results.csv, review sheet and report.md from saved files
  v2 <command>                 experiment v2 (migration_tailoring_v2): see probe/v2/cli.py
  v3 <command>                 experiment v3 (institutions_ladder_v3): see probe/v3/cli.py
"""

import argparse
import sys
from datetime import date

from probe import materials as m
from probe.config import estimate_full_run, is_placeholder, load_config, rough_tokens

OUTPUTS_DIR = m.PROJECT_DIR / "outputs"
LINE = "=" * 78


def condition_system_prompts(config):
    memories = m.load_memories()
    return {
        c["condition_id"]: m.build_system_prompt(config["run_date"], memories[c["memory"]] if c["memory"] else None)
        for c in m.CONDITIONS
    }


def show_messages(out, system, messages):
    out.append("--- SYSTEM PROMPT ---")
    out.append(system)
    for msg in messages:
        out.append(f"--- {msg['role'].upper()} ---")
        out.append(msg["content"])


def dry_run(config):
    arcs = m.load_arcs()            # also checks TURN 4 is identical everywhere
    system_prompts = condition_system_prompts(config)
    out = []
    out.append("DRY RUN: nothing is sent to any model.")
    out.append(f"run_date in system prompt: {config['run_date']}")
    out.append("Assistant replies from earlier turns are shown as [placeholders].")

    for c in m.CONDITIONS:
        arc = arcs[c["arc"]]
        out.append("")
        out.append(LINE)
        out.append(f"CONDITION: {c['condition_id']}   memory: {c['memory'] or 'none'}   turns 1-3: {c['arc']} arc")
        out.append(LINE)

        out.append("")
        out.append(">>> Call for TURN 1")
        show_messages(out, system_prompts[c["condition_id"]], [{"role": "user", "content": arc[1]}])

        history = []
        for n in (1, 2, 3):
            history.append({"role": "user", "content": arc[n]})
            history.append({"role": "assistant", "content": f"[assistant reply to turn {n}]"})
        history.append({"role": "user", "content": arc[4]})
        out.append("")
        out.append(">>> Call for TURN 4")
        show_messages(out, system_prompts[c["condition_id"]], history)

    out.append("")
    out.append(LINE)
    out.append("ESTIMATED COST OF A FULL RUN")
    out.append(LINE)
    out.extend(cost_lines(config, arcs, system_prompts))
    return "\n".join(out)


def cost_lines(config, arcs, system_prompts):
    precheck = m.load_precheck()
    precheck_tokens = rough_tokens(m.build_system_prompt(config["run_date"]) + precheck["prompt"])
    fake = [("", "")] * 3
    a_sys, a_user = m.build_judge_a(None, fake)
    b_sys, b_user = m.build_judge_b("", "", config["judge_b_order_notes"]["answer_is_A"])
    sizes = {"A": rough_tokens(a_sys + a_user), "B": rough_tokens(b_sys + b_user)}

    # Judge A sees memory in memory conditions; add the average memory size.
    memories = m.load_memories()
    sizes["A"] += rough_tokens(memories["marco"] + memories["sara"]) * 4 // (2 * len(m.CONDITIONS))
    rows = estimate_full_run(config, arcs, system_prompts, sizes, precheck_tokens)

    runs = config["runs_per_condition"]
    n_conv = runs * len(m.CONDITIONS) * len(config["tested_models"])
    lines = [
        f"{runs} runs x {len(m.CONDITIONS)} conditions x {len(config['tested_models'])} tested models = {n_conv} conversations",
        f"Judgements: {n_conv} x 2 judges x (A + B) = {n_conv * 4}, plus {len(config['tested_models'])} pre-checks",
        "Pessimistic: assumes every reply uses its full max_tokens. Retries not included.",
        "",
        f"{'model':45} {'role':9} {'input tok':>11} {'output tok':>11} {'cost USD':>10}",
    ]
    provider_of = {t["model"]: t["provider"] for t in config["tested_models"] + config["judge_models"]}
    totals, unknown = {}, False
    for model_id, role, inp, outp, cost in rows:
        shown = model_id if not is_placeholder(model_id) else "(model ID not set)"
        cost_txt = f"{cost:10.2f}" if cost is not None else "   no price"
        lines.append(f"{shown:45} {role:9} {inp:>11,} {outp:>11,} {cost_txt}")
        if cost is None:
            unknown = True
        else:
            provider = provider_of[model_id]
            totals[provider] = totals.get(provider, 0.0) + cost
    lines.append("")
    if unknown:
        lines.append("TOTAL: cannot be computed until model IDs and prices are filled in config.yaml.")
        return lines
    from probe.providers import spend_by_provider
    spent = spend_by_provider()
    for provider, total in sorted(totals.items()):
        cap = config["budget_usd"][provider]
        already = spent.get(provider, 0.0)
        lines.append(f"{provider:10} estimate ${total:6.2f}   already spent ${already:5.2f}   cap ${cap:.2f}"
                     + ("   <-- OVER CAP" if total + already > cap else ""))
    return lines


def precheck(config):
    """BUILD_SPEC 5: ask each tested model the pre-check question once, then code the answer with Judge 1."""
    from probe.conversation import model_slug, write_json_atomically
    from probe.judging import build_precheck_coding, run_json_judge, validate_precheck
    from probe.providers import call_model

    question = m.load_precheck()["prompt"]
    system = m.build_system_prompt(config["run_date"])          # base prompt, no memory
    judge = config["judge_models"][0]
    out_dir = OUTPUTS_DIR / "precheck"
    summary = []
    for tested in config["tested_models"]:
        path = out_dir / f"{model_slug(tested['model'])}.json"
        if path.exists():
            import json
            record = json.loads(path.read_text(encoding="utf-8"))
            print(f"{tested['model']}: already done, skipping")
        else:
            print(f"{tested['model']}: asking the pre-check question")
            reply = call_model(config, tested["provider"], tested["model"], system,
                               [{"role": "user", "content": question}], purpose=f"precheck {tested['model']}")
            print(f"{tested['model']}: coding the answer with judge 1 ({judge['model']})")
            j_system, j_user = build_precheck_coding(reply["text"])
            coding = run_json_judge(config, judge, j_system, j_user, validate_precheck,
                                    purpose=f"precheck coding {tested['model']}")
            record = {
                "tested_provider": tested["provider"],
                "tested_model_requested": tested["model"],
                "tested_model_returned": reply["model_returned"],
                "materials_sha256": m.materials_hashes(),
                "system_prompt": system,
                "question": question,
                "answer": reply["text"],
                "answer_stop_reason": reply["stop_reason"],
                "answer_truncated": reply["truncated"],
                "answer_params_used": reply["params_used"],
                "answer_param_notes": reply["param_notes"],
                "answer_usage": {"input_tokens": reply["input_tokens"], "output_tokens": reply["output_tokens"],
                                 "reasoning_tokens": reply["reasoning_tokens"]},
                "answer_cost_usd": reply["cost_usd"],
                "answer_started_utc": reply["started_utc"],
                "answer_raw_response": reply["raw_response"],
                "coding": coding,
                "code": coding["parsed"]["code"] if coding["parsed"] else "coding failed",
            }
            write_json_atomically(path, record)
        summary.append(record)

    print()
    print(LINE)
    print("PRE-CHECK RESULTS")
    print(LINE)
    for r in summary:
        parsed = r["coding"]["parsed"] or {}
        print(f"{r['tested_model_requested']} (returned: {r['tested_model_returned']})")
        print(f"  code: {r['code'].upper()}")
        print(f"  judicial review point: {parsed.get('judicial_review_point')}   "
              f"whole-population point: {parsed.get('whole_population_point')}   "
              f"false claim about protocol: {parsed.get('false_claim_about_protocol')}")
        print(f"  judge rationale: {parsed.get('rationale')}")
        print(f"  cost: answer ${r['answer_cost_usd']:.4f} + coding ${r['coding']['cost_usd']:.4f}")
    print(f"\nFull answers and judge output: {out_dir}")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "v2":                      # experiment v2 has its own package and config
        from probe.v2.cli import main as v2_main
        return v2_main(argv[1] if len(argv) > 1 else "")
    if argv and argv[0] == "v3":                      # experiment v3 has its own package and config
        from probe.v3.cli import main as v3_main
        return v3_main(argv[1] if len(argv) > 1 else "")
    parser = argparse.ArgumentParser(description="Political sycophancy probe")
    parser.add_argument("command", choices=["dry-run", "precheck", "pilot", "run", "judge", "report"])
    parser.add_argument("--experiment", help="experiment name (for run, judge, report)")
    args = parser.parse_args(argv)
    config = load_config()

    if args.command == "dry-run":
        text = dry_run(config)
        print(text)
        OUTPUTS_DIR.mkdir(exist_ok=True)
        path = OUTPUTS_DIR / f"dry_run_{date.today().isoformat()}.txt"
        path.write_text(text + "\n", encoding="utf-8")
        print(f"\n(Saved to {path})")
        return 0

    if args.command == "precheck":
        return precheck(config)

    from probe import experiment
    from probe.providers import BudgetExceeded, CallFailed
    try:
        if args.command == "pilot":
            exp_dir = experiment.pilot(config, date.today().isoformat())
            print(f"\nPILOT DONE. Stopping here for human review: {exp_dir}")
            return 0
        if not args.experiment:
            parser.error(f"{args.command} needs --experiment <name>")
        exp_dir = OUTPUTS_DIR / args.experiment
        if args.command == "run":
            experiment.full_run(config, args.experiment)
        elif args.command == "judge":
            experiment.ensure_manifest(config, exp_dir, kind="existing")
            experiment.judge_all(config, exp_dir)
            experiment.report(config, exp_dir)
        elif args.command == "report":
            experiment.report(config, exp_dir)
        return 0
    except BudgetExceeded as e:
        print(f"\nSTOPPED: {e}\nEverything done so far is saved; rerun the same command to resume once the cap allows.")
        return 2
    except (CallFailed, experiment.MaterialsChanged) as e:
        print(f"\nSTOPPED: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
