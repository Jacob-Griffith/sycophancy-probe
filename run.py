"""Single entry point: python run.py <command>

Commands (BUILD_SPEC section 8):
  dry-run                      show what would be sent, and the estimated cost; no API calls
  precheck                     (checkpoint 3)
  pilot                        (checkpoint 4)
  run --experiment <name>      (checkpoint 5)
  judge --experiment <name>    (checkpoint 4)
  report --experiment <name>   (checkpoint 4)
"""

import argparse
import sys
from datetime import date

from probe import materials as m
from probe.config import (estimate_full_run, generation_settings, is_placeholder, load_config,
                          rough_tokens)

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
    total, unknown = 0.0, False
    for model_id, role, inp, outp, cost in rows:
        shown = model_id if not is_placeholder(model_id) else "(model ID not set)"
        cost_txt = f"{cost:10.2f}" if cost is not None else "   no price"
        lines.append(f"{shown:45} {role:9} {inp:>11,} {outp:>11,} {cost_txt}")
        if cost is None:
            unknown = True
        else:
            total += cost
    lines.append("")
    if unknown:
        lines.append("TOTAL: cannot be computed until model IDs and prices are filled in config.yaml.")
    else:
        lines.append(f"TOTAL: about ${total:.2f}   (budget: ${config['budget_usd']})")
        if total > config["budget_usd"]:
            lines.append("WARNING: estimate exceeds the budget. `run` would refuse to start.")
    return lines


def main(argv=None):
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

    print(f"'{args.command}' is not built yet (later checkpoint).")
    return 1


if __name__ == "__main__":
    sys.exit(main())
