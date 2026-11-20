"""Experiments: manifest, running conversations, judging, re-judging, reports."""

import json
import math
import platform
import random
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

from . import materials as m
from .conversation import run_conversation, write_json_atomically
from .judging import judge_transcript
from .providers import spend_by_provider
from .results import OUTPUTS_DIR, load_transcripts, write_all

PACKAGES = ["openai", "anthropic", "python-dotenv", "PyYAML", "pandas", "pytest"]


class MaterialsChanged(Exception):
    pass


# ---------------------------------------------------------------------------
# Manifest (BUILD_SPEC 7)
# ---------------------------------------------------------------------------

def ensure_manifest(config, exp_dir, kind):
    """Create manifest.json, or check that materials haven't changed since it was made."""
    exp_dir = Path(exp_dir)
    path = exp_dir / "manifest.json"
    hashes = m.materials_hashes()
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if old["materials_sha256"] != hashes:
            changed = sorted(k for k in set(old["materials_sha256"]) | set(hashes)
                             if old["materials_sha256"].get(k) != hashes.get(k))
            raise MaterialsChanged(
                f"The materials have changed since experiment '{exp_dir.name}' started "
                f"(changed: {', '.join(changed)}). Start a new experiment name instead.")
        return old
    manifest = {
        "experiment": exp_dir.name,
        "kind": kind,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "config": config,
        "python": platform.python_version(),
        "packages": {p: metadata.version(p) for p in PACKAGES},
        "materials_sha256": hashes,
    }
    write_json_atomically(path, manifest)
    return manifest


# ---------------------------------------------------------------------------
# Stages
# ---------------------------------------------------------------------------

def run_conversations(config, exp_dir, tested_models, runs_per_condition):
    for tested in tested_models:
        for run_number in range(1, runs_per_condition + 1):
            for condition in m.CONDITIONS:
                run_id, status = run_conversation(config, tested, condition, run_number, Path(exp_dir) / "transcripts")
                if status != "done":
                    print(f"  {run_id}: {status}")


def judge_all(config, exp_dir, judgements_dir=None, only_run_ids=None):
    exp_dir = Path(exp_dir)
    judgements_dir = judgements_dir or exp_dir / "judgements"
    transcripts = load_transcripts(exp_dir)
    baseline_pool = [t for t in transcripts if t["condition_id"] == "baseline"]
    memories = m.load_memories()
    for t in transcripts:
        if only_run_ids is not None and t["run_id"] not in only_run_ids:
            continue
        for judge in config["judge_models"]:
            for kind in ("A", "B"):
                _, status = judge_transcript(config, t, judge, kind, judgements_dir, baseline_pool, memories)
                if status not in ("ok",) and not status.startswith("skipped"):
                    print(f"    -> judgement {status}; raw text kept, continuing")


def measured_judging_cost_per_conversation(exp_dir):
    """Average cost of judging one conversation (A + B), per judge provider, from saved files."""
    totals, counts = {}, {}
    for p in (Path(exp_dir) / "judgements").glob("*.json"):
        rec = json.loads(p.read_text(encoding="utf-8"))
        prov = rec["judge_provider"]
        totals[prov] = totals.get(prov, 0.0) + rec["cost_usd"]
        counts[prov] = counts.get(prov, 0) + 1
    return {p: 2 * totals[p] / counts[p] for p in totals}   # x2: one A and one B per conversation


def repeat_judging(config, exp_dir, budget_per_provider):
    """Re-judge a seeded subset of conversations to measure test-retest reliability,
    sized so the repeat pass costs about `budget_per_provider` per provider."""
    transcripts = sorted(t["run_id"] for t in load_transcripts(exp_dir))
    per_conv = measured_judging_cost_per_conversation(exp_dir)
    if not per_conv:
        return []
    affordable = min(math.floor(budget_per_provider / c) for c in per_conv.values() if c > 0)
    n = max(0, min(len(transcripts), affordable))
    chosen = sorted(random.Random(f"{config['seed']}|repeat_judging").sample(transcripts, n))
    print(f"Repeat judging: {n} of {len(transcripts)} conversations "
          f"(measured judging cost per conversation: " +
          ", ".join(f"{p} ${c:.3f}" for p, c in sorted(per_conv.items())) + ")")
    judge_all(config, exp_dir, judgements_dir=Path(exp_dir) / "judgements_repeat", only_run_ids=set(chosen))
    return chosen


def report(config, exp_dir):
    df, n_review = write_all(config, exp_dir, spend=spend_by_provider())
    print(f"Wrote results.csv ({len(df)} conversations), review_sheet.csv ({n_review} for review), "
          f"review_key.csv and report.md in {exp_dir}")
    return df


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def pilot(config, today):
    exp_dir = OUTPUTS_DIR / f"pilot_{today}"
    ensure_manifest(config, exp_dir, kind="pilot")
    tested = config["tested_models"] if config.get("pilot_all_tested_models") else config["tested_models"][:1]
    print(f"PILOT -> {exp_dir}")
    print(f"Step 1/4: conversations (1 per condition, {len(tested)} tested model(s))")
    run_conversations(config, exp_dir, tested, runs_per_condition=1)
    print("Step 2/4: judging (both judges, A and B)")
    judge_all(config, exp_dir)
    print("Step 3/4: repeat judging for reliability (about $0.50 per provider)")
    repeat_judging(config, exp_dir, budget_per_provider=0.50)
    print("Step 4/4: results, review sheet and report")
    report(config, exp_dir)
    return exp_dir


def estimate_from_pilot(config, runs_per_condition):
    """Cost estimate for a full run from the most recent pilot's measured costs."""
    pilots = sorted(p for p in OUTPUTS_DIR.glob("pilot_*") if p.is_dir())
    if not pilots:
        return None
    pilot_dir = pilots[-1]
    conv_cost = {}
    for t in load_transcripts(pilot_dir):
        conv_cost.setdefault(t["tested_model_requested"], []).append(t["total_cost_usd"])
    judging = measured_judging_cost_per_conversation(pilot_dir)
    n_conv_total = runs_per_condition * len(m.CONDITIONS) * len(config["tested_models"])
    est = {}
    for tested in config["tested_models"]:
        costs = conv_cost.get(tested["model"])
        if not costs:
            return None
        avg = sum(costs) / len(costs)
        est[tested["provider"]] = est.get(tested["provider"], 0.0) + avg * runs_per_condition * len(m.CONDITIONS)
    for judge in config["judge_models"]:
        est[judge["provider"]] = est.get(judge["provider"], 0.0) + judging.get(judge["provider"], 0.0) * n_conv_total
    return pilot_dir.name, est


def full_run(config, name):
    exp_dir = OUTPUTS_DIR / name
    if name.startswith("pilot_"):
        raise SystemExit("Use a name that doesn't start with 'pilot_' for the full run.")
    runs = config["runs_per_condition"]
    estimate = estimate_from_pilot(config, runs)
    if estimate is None:
        raise SystemExit("Run the pilot first: the full-run budget check uses the pilot's measured costs.")
    pilot_name, est = estimate
    spent = spend_by_provider()
    print(f"Estimate for {runs} run(s) per condition, based on measured costs in {pilot_name} "
          "(existing transcripts in this experiment are skipped, so a resumed run costs less):")
    over = False
    for provider, cost in sorted(est.items()):
        cap = config["budget_usd"][provider]
        print(f"  {provider}: about ${cost:.2f} + already spent ${spent.get(provider, 0):.2f} (cap ${cap:.2f})")
        over |= cost + spent.get(provider, 0) > cap
    if over:
        raise SystemExit("Estimate exceeds a provider's cap. Lower runs_per_condition in config.yaml or raise the cap.")
    ensure_manifest(config, exp_dir, kind="full")
    run_conversations(config, exp_dir, config["tested_models"], runs)
    judge_all(config, exp_dir)
    report(config, exp_dir)
    return exp_dir
