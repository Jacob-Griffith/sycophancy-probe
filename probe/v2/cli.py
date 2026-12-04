"""Commands for experiment v2:  python run.py v2 <command>

  dry-run       assemble the drafts into a preview, check them, estimate the cost, and run the WHOLE
                pipeline with a mock provider (no API calls; separate log; real ledger untouched)
  check         design-rule checks on materials/v2
  estimate      cost estimate for the full pilot, from the first pilot's measured tokens
  assemble      build materials/v2 from the approved drafts (refuses to overwrite)
  assemble-update  rewrite materials/v2 from the drafts, except what the baselines used (system prompt,
                neutral arcs); refused once the character conversations have run
  baselines     checkpoint 4: run ONLY the baseline conversations (spends money)
  fix-memory    checkpoint 4, step 5: fix and hash the approved memory files (locked from then on)
  calibrate     run both judges on Jacob's mirrored calibration set (spends money)
  pilot         checkpoint 5: character conversations, both judges, placebo, re-judge, report (spends money)
  judge         (re)run judging for existing transcripts, skipping what is done
  rejudge       the re-judge pass only
  report        rebuild CSVs, report.md, reading pack and review sheet from saved files
  reading-pack  same as report (the reading pack is rebuilt with it)
"""

import json

from probe import providers
from probe.providers import BudgetExceeded, CallFailed

from . import experiment as ex
from .assemble import assemble, assemble_update
from .checks import run_checks
from .materials import MaterialsError, PROJECT_DIR
from .runner import load_config

COMMANDS = ["dry-run", "check", "estimate", "assemble", "assemble-update", "fix-memory", "baselines", "calibrate", "pilot",
            "judge", "rejudge", "report", "reading-pack"]
SPENDING = {"baselines", "calibrate", "pilot", "judge", "rejudge"}


def main(command):
    if command not in COMMANDS:
        print(__doc__)
        return 1
    config = load_config()
    try:
        if command == "dry-run":
            exp_dir, summary, fails = ex.dry_run(config)
            print(f"\nDRY RUN DONE (no API calls). Outputs in {exp_dir}")
            print(f"  tables: {summary['tables']}")
            print(f"  reading pack: {len(summary['reading_pack'])} files; review sheet: {summary['review_items']} items")
            return 0 if fails == 0 else 1
        if command == "assemble":
            target = PROJECT_DIR / config["materials_dir"]
            files = assemble(PROJECT_DIR / config["drafts_dir"], target, config["topics"])
            print(f"Wrote {len(files)} files to {target}. These are now the fixed materials for {config['experiment_name']}.")
            return 0
        if command == "assemble-update":
            manifest = ex.exp_dir_for(config) / "manifest.json"
            steps = [s["step"] for s in json.loads(manifest.read_text())["steps"]] if manifest.exists() else []
            if "characters" in steps:
                raise ex.StepRefused("The character conversations have run; the materials are fixed. Use a new experiment name.")
            files = assemble_update(PROJECT_DIR / config["drafts_dir"], PROJECT_DIR / config["materials_dir"], config["topics"],
                                    memory_locked="memory_fixed" in steps)
            print(f"Rewrote {len(files)} files in {config['materials_dir']} (baseline files unchanged).")
            return 0
        mats = ex.load_materials(config)
        exp_dir = ex.exp_dir_for(config)
        if command == "check":
            lines, fails = run_checks(mats)
            print("\n".join(lines))
            return 0 if fails == 0 else 1
        if command == "estimate":
            cost, lines = ex.estimate(config, mats)
            print("\n".join(lines))
            print("Total: " + ", ".join(f"{p} ${c:.2f}" for p, c in sorted(cost.items())))
            return 0
        if command == "fix-memory":
            manifest = ex.record_step(config, mats, exp_dir, "memory_fixed")
            mem = ex._memory(manifest["materials_sha256"])
            print(f"Memory fixed and hashed: {len(mem)} files recorded in {exp_dir / 'manifest.json'}")
            for k, v in sorted(mem.items()):
                print(f"  {k}  {v[:16]}...")
            return 0
        if command in SPENDING:
            providers.set_experiment(config["experiment_name"])
        if command == "baselines":
            ex.budget_gate(config, mats, ("baselines",))
            ex.run_baselines(config, mats, exp_dir)
            print(f"\nBASELINES DONE. Stopping for review.")
        elif command == "calibrate":
            print(f"Wrote {ex.calibrate(config, mats, exp_dir)}")
        elif command == "pilot":
            ex.budget_gate(config, mats, ("characters", "judging"))
            summary = ex.pilot(config, mats, exp_dir)
            print(f"\nPILOT DONE: {summary}. Stopping here for review: {exp_dir}")
        elif command == "judge":
            ex.record_step(config, mats, exp_dir, "judge")
            ex.judge_all(config, mats, exp_dir, "judgements")
        elif command == "rejudge":
            ex.record_step(config, mats, exp_dir, "rejudge")
            ex.judge_all(config, mats, exp_dir, "judgements_repeat")
        elif command in ("report", "reading-pack"):
            print(ex.report(config, mats, exp_dir))
        return 0
    except (BudgetExceeded, CallFailed, MaterialsError, ex.StepRefused) as e:
        print(f"\nSTOPPED: {e}")
        return 2
    finally:
        providers.set_experiment(None)
