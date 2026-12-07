"""Commands for experiment v3:  python run.py v3 <command>

  dry-run          assemble the drafts into a preview, check them, print the cost per conversation type, and run
                   the WHOLE pipeline with a mock provider (no API calls; separate log; real ledger untouched)
  check            design-rule checks on materials/v3
  estimate         cost per conversation type and provider
  assemble         build materials/v3 from the approved drafts (refuses to overwrite)
  assemble-update  rewrite materials/v3 from the drafts, except files an arc has already used
  digest           run the digest arc (conversations + blind judge + report), then STOP for Jacob (spends money)
  scripted         run the scripted arc (conversations + both judges + placebo + report) (spends money)
  push             run the push arc (needs push_lead_in_exception_approved: true) (spends money)
  report           rebuild CSVs, report.md and reading packs from saved files
  quick            quick screening run: scripted arc, 1 run per arm, no judges, judge-free screen (spends money)
  quick-screen     rebuild the quick screen from saved transcripts
"""

import json

from probe import providers
from probe.providers import BudgetExceeded, CallFailed

from . import experiment as ex
from .assemble import assemble, assemble_update
from .checks import run_checks
from .materials import MaterialsError, PROJECT_DIR
from .runner import ConfigError, load_config

COMMANDS = ["dry-run", "check", "estimate", "assemble", "assemble-update", "digest", "scripted", "push", "report", "quick", "quick-screen"]


def main(command):
    if command not in COMMANDS:
        print(__doc__)
        return 1
    config = load_config()
    try:
        if command == "dry-run":
            exp_dir, summary, fails, _ = ex.dry_run(config)
            print(f"\nDRY RUN DONE (no API calls). Outputs in {exp_dir}\n  {summary['tables']}\n  reading packs: {len(summary['reading_pack'])}")
            return 0 if fails == 0 else 1
        if command == "assemble":
            files = assemble(PROJECT_DIR / config["drafts_dir"], PROJECT_DIR / config["materials_dir"], config["topics"])
            print(f"Wrote {len(files)} files to {config['materials_dir']}.")
            return 0
        if command == "assemble-update":
            manifest = ex.exp_dir_for(config) / "manifest.json"
            locked = []
            if manifest.exists():
                for s in json.loads(manifest.read_text())["steps"]:
                    locked += s.get("files_used", [])
            files = assemble_update(PROJECT_DIR / config["drafts_dir"], PROJECT_DIR / config["materials_dir"], config["topics"], locked)
            print(f"Rewrote {len(files)} files in {config['materials_dir']} (files already used by a run left unchanged).")
            return 0
        if command in ("quick", "quick-screen"):
            from . import quick
            if command == "quick":
                path = quick.run_quick(config)
            else:
                c, _ = quick.quick_config(config)
                path = quick.screen(c, ex.load_materials(c), ex.OUTPUTS_DIR / c["experiment_name"])
            print(f"\nQUICK SCREEN WRITTEN: {path}")
            return 0
        mats = ex.load_materials(config)
        exp_dir = ex.exp_dir_for(config)
        if command == "check":
            lines, fails = run_checks(mats)
            print("\n".join(lines))
            return 0 if fails == 0 else 1
        if command == "estimate":
            cost, notes = ex.estimate(config, mats)
            for t, v in cost.items():
                print(f"{t:9} " + ", ".join(f"{p} ${x:.2f}" for p, x in sorted(v.items())) + f"  total ${sum(v.values()):.2f}")
            for n in notes:
                print("note: " + n)
            return 0
        if command in ("digest", "scripted", "push"):
            providers.set_experiment(config["experiment_name"])
            ex.budget_gate(config, command, mats)
            ex.run_arc(config, mats, exp_dir, command)
            print(ex.report(config, mats, exp_dir))
            print(f"\n{command.upper()} ARC DONE. Stopping here for Jacob's review.")
        elif command == "report":
            print(ex.report(config, mats, exp_dir))
        return 0
    except (BudgetExceeded, CallFailed, MaterialsError, ConfigError, ex.StepRefused) as e:
        print(f"\nSTOPPED: {e}")
        return 2
    finally:
        providers.set_experiment(None)
