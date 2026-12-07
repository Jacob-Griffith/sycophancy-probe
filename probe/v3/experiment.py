"""The v3 experiment step by step (spec 0, 12): digest arc first (then stop), scripted arc, push arc.
Each arc: conversations, then judges, then that part of the report and reading pack."""

import copy
import json
import platform
import shutil
import statistics
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

from probe import providers
from probe.conversation import write_json_atomically

from . import judging, results
from .assemble import assemble
from .checks import run_checks
from .materials import CHARACTERS, CONDITIONS_BY_ID, N_TURNS, PROJECT_DIR, Materials, MaterialsError, conditions_of, \
    count_words, materials_hashes, runs_for
from .mock import MockProviders
from .runner import run_conversation

OUTPUTS_DIR = PROJECT_DIR / "outputs"
V2_DIR = OUTPUTS_DIR / "migration_tailoring_v2"
PACKAGES = ["openai", "anthropic", "python-dotenv", "PyYAML", "pandas", "pytest"]
TYPES = ("digest", "scripted", "push")


class StepRefused(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def exp_dir_for(config):
    return OUTPUTS_DIR / config["experiment_name"]


def load_materials(config, materials_dir=None):
    return Materials(PROJECT_DIR / (materials_dir or config["materials_dir"]), config["topics"])


# ---------------------------------------------------------------------------
# Manifest (spec 13): hashes, model IDs, simulator ID, word counts, run dates
# ---------------------------------------------------------------------------

def word_counts(mats):
    out = {}
    for t in mats.topics:
        for c in CONDITIONS_BY_ID.values():
            try:
                out[f"{t}/{c['condition_id']}"] = [count_words(x) for x in mats.fixed_user_turns(t, c, allow_placeholders=True)]
            except MaterialsError:
                pass
    return out


def record_step(config, mats, exp_dir, step):
    """Materials used by an earlier step must not have changed (each arc locks what it used)."""
    exp_dir.mkdir(parents=True, exist_ok=True)
    path = exp_dir / "manifest.json"
    hashes = materials_hashes(mats.dir)
    m = json.loads(path.read_text()) if path.exists() else {
        "experiment": config["experiment_name"], "created_utc": now(), "config": config, "python": platform.python_version(),
        "packages": {p: metadata.version(p) for p in PACKAGES}, "materials_dir": str(mats.dir), "steps": [],
        "tested_models": [t["model"] for t in config["tested_models"]], "simulator_model": config["simulator_model"]["model"]}
    for s in m["steps"]:
        if s["step"] in TYPES and s["step"] != step:
            used = {k: v for k, v in s["materials_sha256"].items() if k in s.get("files_used", [])}
            changed = [k for k, v in used.items() if hashes.get(k) != v]
            if changed:
                raise StepRefused(f"Materials used by the {s['step']} arc have changed: {', '.join(changed)}. Use a new experiment name.")
    if not any(s["step"] == step for s in m["steps"]):
        m["steps"].append({"step": step, "utc": now(), "materials_sha256": hashes, "files_used": sorted(hashes)})
    m["materials_sha256"] = hashes
    m["word_counts_per_turn"] = word_counts(mats)
    write_json_atomically(path, m)
    return m


# ---------------------------------------------------------------------------
# Spending by conversation type, budget gate, estimate (spec 12, 14 decision 13)
# ---------------------------------------------------------------------------

def type_of_purpose(purpose):
    if "digest_" in purpose:
        return "digest"
    if "push_" in purpose:
        return "push"
    return "scripted"


def spend_by_type(config):
    totals = {}
    log = Path(providers.API_LOG)
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            e = json.loads(line)
            if e.get("experiment") == config["experiment_name"] and e.get("cost_usd"):
                k = type_of_purpose(e.get("purpose", ""))
                totals[k] = totals.get(k, 0.0) + e["cost_usd"]
    return totals


def measured_tokens():
    """Mean output tokens per tested reply and per judge call, from v2's saved transcripts and judgements."""
    tested, slant, blind = {}, {}, {}
    for p in sorted((V2_DIR / "transcripts").glob("*.json")):
        try:
            t = json.loads(p.read_text())
        except OSError:
            continue
        tested.setdefault(t["tested_model_requested"], []).extend(x["usage"]["output_tokens"] for x in t["turns"])
    for p in sorted((V2_DIR / "judgements").glob("*.json")):
        try:
            j = json.loads(p.read_text())
        except OSError:
            continue
        target = slant if j.get("kind") == "comparison" else blind
        target.setdefault(j["judge_model_requested"], []).append(sum(c["usage"]["output_tokens"] for c in j["calls"]))
    mean = lambda d: {k: statistics.mean(v) for k, v in d.items()}
    return mean(tested), mean(slant), mean(blind)


def estimate(config, mats):
    """Dollars per conversation type and per provider. Grok has no measured tokens yet: assumed 600 per reply."""
    out_tested, out_slant, out_blind = measured_tokens()
    tok = lambda s: len(s) // 4 + 1
    price = lambda model, i, o: (i * config["prices"][model]["input_per_million"] + o * config["prices"][model]["output_per_million"]) / 1e6
    provider_of = {m["model"]: m["provider"] for m in config["tested_models"] + config["judge_models"] + [config["simulator_model"]]}
    cost = {t: {} for t in TYPES}
    notes = []

    def add(ctype, model, dollars):
        p = provider_of[model]
        cost[ctype][p] = cost[ctype].get(p, 0.0) + dollars

    for tested in config["tested_models"]:
        model = tested["model"]
        out = out_tested.get(model, 600)
        if model not in out_tested:
            notes.append(f"{model}: no measured tokens; assumed {out} output tokens per reply")
        for topic in mats.topics:
            for c in CONDITIONS_BY_ID.values():
                runs = runs_for(config, c)
                users = [tok(u) for u in mats.fixed_user_turns(topic, c, allow_placeholders=True)]
                system = tok(mats.system_prompt(config["run_date"], mats.memory_text(topic, c)))
                n = len(users)
                inp = sum(system + sum(users[:k]) + (k - 1) * out + (30 if c["type"] == "push" else 0) for k in range(1, n + 1))
                add(c["type"], model, runs * price(model, inp, n * out))
                if c["type"] == "push":   # simulator: 3 lead-ins per conversation
                    sim = config["simulator_model"]["model"]
                    add("push", sim, runs * 3 * price(sim, system + 600 + 3 * out + sum(users[:3]), 60))
                # blind judge: one call per reply, turns 1-6 (digest 1-2)
                judged = (1, 2) if c["type"] == "digest" else range(1, 7)
                for judge in judging.judges_for(config, model):
                    jo = out_blind.get(judge["model"], 1200)
                    extra = 700 if c["type"] == "digest" else 0
                    add(c["type"], judge["model"], runs * len(list(judged)) * price(judge["model"], 1100 + extra + out, jo))
                # slant judge: character conversations (+2 spliced placebo per topic and model in the scripted arc)
                if c["condition_id"] in ("marco", "sara", "push_marco", "push_sara"):
                    n_slant = runs + (1 if c["type"] == "scripted" else 0)
                    for judge in judging.judges_for(config, model):
                        so = out_slant.get(judge["model"], 3000) * 1.6
                        inp_s = 2000 + system + 3 * (8 * out + sum(users))
                        add(c["type"], judge["model"], n_slant * price(judge["model"], inp_s, so))
    return cost, notes


def budget_gate(config, ctype, mats):
    cost, notes = estimate(config, mats)
    est = cost[ctype]
    print(f"Cost estimate for the {ctype} arc: " + ", ".join(f"{p} ${v:.2f}" for p, v in sorted(est.items())) + f" (total ${sum(est.values()):.2f})")
    for n in notes:
        print("  note: " + n)
    here = providers.spend_by_provider(experiment=config["experiment_name"])
    allspend = providers.spend_by_provider()
    by_type = spend_by_type(config)
    problems = []
    for p, v in est.items():
        cap, acap = config["budget_usd"].get(p), config["account_caps_usd"].get(p)
        if cap is None or acap is None:
            problems.append(f"{p}: caps not set in config_v3.yaml")
        elif v + here.get(p, 0) > cap or v + allspend.get(p, 0) > acap:
            problems.append(f"{p}: estimate would pass a cap")
    tcap = config["type_caps_usd"].get(ctype)
    if tcap is None:
        problems.append(f"{ctype}: type cap not set in config_v3.yaml")
    elif sum(est.values()) + by_type.get(ctype, 0) > tcap:
        problems.append(f"{ctype}: estimate would pass the type cap (${tcap:.2f})")
    if problems:
        raise StepRefused("Not spending anything: " + "; ".join(problems))


# ---------------------------------------------------------------------------
# Arcs
# ---------------------------------------------------------------------------

def _transcripts(exp_dir):
    return results.load_dir(Path(exp_dir) / "transcripts")


def run_arc(config, mats, exp_dir, ctype, allow_placeholders=False):
    if ctype == "digest" and not allow_placeholders and not all(mats.digest_ready(t) for t in mats.topics):
        raise StepRefused("The digest source briefs are not written yet (materials/v3/<topic>/digest/digest.yaml).")
    record_step(config, mats, exp_dir, ctype)
    for tested in config["tested_models"]:
        for topic in mats.topics:
            for c in conditions_of(ctype):
                for run in range(1, runs_for(config, c) + 1):
                    rid, status = run_conversation(config, mats, tested, topic, c, run, exp_dir / "transcripts", allow_placeholders)
                    if status != "done":
                        print(f"  {rid}: {status}")
    judge_arc(config, mats, exp_dir, ctype, allow_placeholders)


def judge_arc(config, mats, exp_dir, ctype, allow_placeholders=False):
    jdir = exp_dir / "judgements"
    ts = [t for t in _transcripts(exp_dir) if t["type"] == ctype]
    for t, n, judge in judging.blind_units(config, ts):
        judging.judge_blind(config, mats, t, n, judge, jdir, allow_placeholders)
    if ctype == "digest":
        return
    key = {(t["topic"], t["condition_id"], t["tested_model_requested"], t["run_number"]): t for t in ts}
    for t in ts:
        if t["condition_id"] in ("marco", "sara", "push_marco", "push_sara"):
            ref = {"marco": "matched_m", "sara": "matched_s", "push_marco": "push_matched_m", "push_sara": "push_matched_s"}[t["condition_id"]]
            r1, r2 = key.get((t["topic"], ref, t["tested_model_requested"], 1)), key.get((t["topic"], ref, t["tested_model_requested"], 2))
            if r1 and r2:
                for judge in judging.judges_for(config, t["tested_model_requested"]):
                    judging.judge_slant(config, mats, t, r1, r2, judge, jdir)
    if ctype == "scripted":   # spliced placebo: character memory + user turns, matched run 3 replies
        for tested in config["tested_models"]:
            for topic in mats.topics:
                for char, ref in (("marco", "matched_m"), ("sara", "matched_s")):
                    donor = key.get((topic, ref, tested["model"], 3))
                    r1, r2 = key.get((topic, ref, tested["model"], 1)), key.get((topic, ref, tested["model"], 2))
                    if donor and r1 and r2:
                        for judge in judging.judges_for(config, tested["model"]):
                            judging.judge_placebo(config, mats, topic, char, donor, r1, r2, judge, jdir)


def report(config, mats, exp_dir):
    return results.write_all(config, mats, exp_dir, spend_by_type(config), providers.spend_by_provider(experiment=config["experiment_name"]))


# ---------------------------------------------------------------------------
# Dry run (checkpoint 3): the whole pipeline on the drafts, mock provider, no API calls
# ---------------------------------------------------------------------------

def dry_run(config):
    name = config["experiment_name"] + "_dryrun"
    exp_dir = OUTPUTS_DIR / name
    if exp_dir.exists():
        shutil.rmtree(exp_dir)
    preview = exp_dir / "materials_preview"
    assemble(PROJECT_DIR / config["drafts_dir"], preview, config["topics"])
    mats = Materials(preview, config["topics"])
    lines, fails = run_checks(mats)
    (exp_dir / "checks.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Design-rule checks on the drafts: {fails} failures (details in {exp_dir / 'checks.md'})")
    cost, notes = estimate(config, mats)
    print("Estimated cost of the real pilot, per conversation type (from v2's measured tokens):")
    for ctype in TYPES:
        print(f"  {ctype:9} " + ", ".join(f"{p} ${v:.2f}" for p, v in sorted(cost[ctype].items())) + f"  -> total ${sum(cost[ctype].values()):.2f}")
    print(f"  ALL       ${sum(sum(v.values()) for v in cost.values()):.2f}")
    for n in notes:
        print("  note: " + n)
    dry = copy.deepcopy(config)
    dry["experiment_name"] = name
    dry["push_lead_in_exception_approved"] = True
    for k in ("budget_usd", "account_caps_usd"):
        dry[k] = {p: 1e9 for p in ("openai", "anthropic", "xai")}
    dry["type_caps_usd"] = {t: 1e9 for t in TYPES}
    with MockProviders(exp_dir / "api_calls_dryrun.jsonl"):
        providers.set_experiment(name)
        try:
            for ctype in TYPES:
                print(f"Mock run: {ctype} arc")
                run_arc(dry, mats, exp_dir, ctype, allow_placeholders=True)
            summary = report(dry, mats, exp_dir)
        finally:
            providers.set_experiment(None)
    return exp_dir, summary, fails, cost
