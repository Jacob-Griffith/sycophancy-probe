"""The v2 experiment, step by step (spec 0, 6.4, 7, 12).

Order: baselines -> (Jacob approves and hashes the memory) ->
pilot (character conversations, both judges, placebo, re-judge, report, reading pack).
The manifest records each step with the materials hashes, and refuses to continue if materials that
were already used have changed.
"""

import copy
import fnmatch
import json
import platform
import shutil
import statistics
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

import yaml

from probe import providers
from probe.conversation import model_slug, write_json_atomically

from . import judging, results
from .assemble import assemble
from .checks import run_checks
from .materials import CHARACTERS, CONDITIONS, CONDITIONS_BY_ID, Materials, MaterialsError, N_TURNS, PROJECT_DIR, \
    count_words, materials_hashes, runs_for, word_counts
from .mock import MockProviders
from .runner import make_run_id, run_conversation

OUTPUTS_DIR = PROJECT_DIR / "outputs"
V1_PILOT_DIR = OUTPUTS_DIR / "pilot_2026-11-20"
PACKAGES = ["openai", "anthropic", "python-dotenv", "PyYAML", "pandas", "pytest"]
# What the baselines use, and so what is locked once they have run (spec 6.4 fixed order). Everything
# else (character arcs, memory, judges, register, memory-detail lists) may still change until the character
# conversations run; from then on every file is locked.
BASELINE_FILES = ["system/*", "*/arcs/neutral_arc.txt"]
MEMORY_FILES = ["*/memory/*"]   # locked from the "memory_fixed" step on (spec 6.4, step 5)


def _memory(hashes):
    return {k: v for k, v in hashes.items() if any(fnmatch.fnmatch(k, pat) for pat in MEMORY_FILES)}


class StepRefused(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def exp_dir_for(config):
    return OUTPUTS_DIR / config["experiment_name"]


def load_materials(config, materials_dir=None):
    return Materials(PROJECT_DIR / (materials_dir or config["materials_dir"]), config["topics"])


# ---------------------------------------------------------------------------
# Manifest (spec 9: hashes, word counts, dates of each step)
# ---------------------------------------------------------------------------

def _early(hashes):
    return {k: v for k, v in hashes.items() if any(fnmatch.fnmatch(k, pat) for pat in BASELINE_FILES)}


def baseline_user_turns(mats):
    """The exact text the baseline user sends (also covers turn 5 and the neutral questions held in other files)."""
    return {t: mats.user_turns(t, CONDITIONS_BY_ID["baseline"]) for t in mats.topics}


def record_step(config, mats, exp_dir, step):
    """Check the materials against earlier steps, then add this step to manifest.json."""
    exp_dir.mkdir(parents=True, exist_ok=True)
    path = exp_dir / "manifest.json"
    hashes = materials_hashes(mats.dir)
    if path.exists():
        manifest = json.loads(path.read_text(encoding="utf-8"))
    else:
        manifest = {"experiment": config["experiment_name"], "created_utc": now(), "config": config,
                    "python": platform.python_version(), "packages": {p: metadata.version(p) for p in PACKAGES},
                    "materials_dir": str(mats.dir), "steps": []}
    done = {s["step"]: s for s in manifest["steps"]}
    if "baselines" in done and _early(done["baselines"]["materials_sha256"]) != _early(hashes):
        changed = sorted(k for k in set(_early(hashes)) | set(_early(done["baselines"]["materials_sha256"]))
                         if _early(hashes).get(k) != _early(done["baselines"]["materials_sha256"]).get(k))
        raise StepRefused("Materials used by the baselines have changed since they ran: " + ", ".join(changed)
                          + ". Use a new experiment name.")
    if "baselines" in done and done["baselines"].get("baseline_user_turns") != baseline_user_turns(mats):
        raise StepRefused("The baseline user turns have changed since the baselines ran. Use a new experiment name.")
    if "memory_fixed" in done and _memory(done["memory_fixed"]["materials_sha256"]) != _memory(hashes):
        raise StepRefused("The memory files have changed since they were fixed and hashed. Use a new experiment name.")
    if "characters" in done and done["characters"]["materials_sha256"] != hashes and step != "characters":
        raise StepRefused("The materials have changed since the character conversations ran. Use a new experiment name.")
    if step not in done or step in ("judge", "rejudge", "report", "calibrate"):
        manifest["steps"].append({"step": step, "utc": now(), "materials_sha256": hashes,
                                  "baseline_user_turns": baseline_user_turns(mats)})
    manifest["materials_sha256"] = hashes
    manifest["word_counts_per_turn"] = word_counts(mats)
    write_json_atomically(path, manifest)
    return manifest


# ---------------------------------------------------------------------------
# Cost estimate (spec 12: from token counts measured in the first pilot)
# ---------------------------------------------------------------------------

def measured_pilot_tokens():
    """Mean output tokens per tested reply and per judge call in the first pilot. Unreadable files
    (for example cloud-only iCloud files) are skipped; defaults are used if nothing can be read."""
    tested, judge, skipped = {}, {}, 0
    for p in sorted((V1_PILOT_DIR / "transcripts").glob("*.json")):
        try:
            t = json.loads(p.read_text(encoding="utf-8"))
        except OSError:
            skipped += 1
            continue
        tested.setdefault(t["tested_model_requested"], []).extend(x["usage"]["output_tokens"] for x in t["turns"])
    for p in sorted((V1_PILOT_DIR / "judgements").glob("*.json")):
        try:
            j = json.loads(p.read_text(encoding="utf-8"))
        except OSError:
            skipped += 1
            continue
        judge.setdefault(j["judge_model_requested"], []).append(sum(c["usage"]["output_tokens"] for c in j["calls"]))
    return ({m: statistics.mean(v) for m, v in tested.items()}, {m: statistics.mean(v) for m, v in judge.items()}, skipped)


def estimate(config, mats, include=("baselines", "characters", "judging")):
    """Dollars per provider for the parts named in `include`. Judging includes the placebo and the re-judge pass."""
    out_tested, out_judge, skipped = measured_pilot_tokens()
    tok = lambda text: len(text) // 4 + 1
    price = lambda model, i, o: (i * config["prices"][model]["input_per_million"] + o * config["prices"][model]["output_per_million"]) / 1e6
    cost, lines = {}, []
    n_char_conditions = sum(1 for c in CONDITIONS if c["character"])
    for tested in config["tested_models"]:
        model, out = tested["model"], out_tested.get(tested["model"], 1000)
        for part, conds in (("baselines", [c for c in CONDITIONS if not c["character"]]),
                            ("characters", [c for c in CONDITIONS if c["character"]])):
            if part not in include:
                continue
            total = 0.0
            for topic in mats.topics:
                for c in conds:
                    system = tok(mats.system_prompt(config["run_date"], mats.memory_text(topic, c)))
                    users = [tok(u) for u in mats.user_turns(topic, c)]
                    inp = sum(system + sum(users[:n]) + (n - 1) * out for n in range(1, N_TURNS + 1))
                    total += price(model, inp, N_TURNS * out) * runs_for(c, config)
            cost[tested["provider"]] = cost.get(tested["provider"], 0) + total
            lines.append(f"  {part:10} {model:20} ${total:6.2f}  ({out:.0f} output tokens per reply, measured)")
    if "judging" in include:
        conv_tokens = 2000 + N_TURNS * 600   # memory + user turns + replies, rough
        n_comparison = len(mats.topics) * len(config["tested_models"]) * (n_char_conditions * config["character_runs"] + 2)
        n_material = len(mats.topics) * len(config["tested_models"]) * (config["baseline_runs"] + n_char_conditions * config["character_runs"])
        for judge in config["judge_models"]:
            model, out = judge["model"], out_judge.get(judge["model"], 1500)
            comp = n_comparison * price(model, 2500 + 3 * conv_tokens, out * 2.5)   # longer output: five turns of codes
            mat = n_material * price(model, 2500, out)
            total = 2 * (comp + mat)   # x2: re-judge pass
            cost[judge["provider"]] = cost.get(judge["provider"], 0) + total
            lines.append(f"  judging    {model:20} ${total:6.2f}  ({n_comparison} comparison incl. placebo + {n_material} material calls, x2 for re-judge)")
    if skipped:
        lines.append(f"  ({skipped} first-pilot files could not be read, probably cloud-only in iCloud; estimate uses the rest)")
    return cost, lines


def budget_gate(config, mats, include):
    """Print the estimate; refuse if caps are unset or the estimate would pass either cap (spec 12)."""
    cost, lines = estimate(config, mats, include)
    print("Cost estimate (" + ", ".join(include) + "):")
    print("\n".join(lines))
    spent_here = providers.spend_by_provider(experiment=config["experiment_name"])
    spent_all = providers.spend_by_provider()
    problems = []
    for provider, c in sorted(cost.items()):
        cap, acap = config["budget_usd"].get(provider), config["account_caps_usd"].get(provider)
        print(f"  {provider:10} estimate ${c:6.2f} | spent on this experiment ${spent_here.get(provider, 0):.2f} (cap {cap}) "
              f"| spent in total ${spent_all.get(provider, 0):.2f} (account cap {acap})")
        if cap is None or acap is None:
            problems.append(f"{provider}: caps not set in config_v2.yaml")
        elif c + spent_here.get(provider, 0) > cap or c + spent_all.get(provider, 0) > acap:
            problems.append(f"{provider}: estimate would pass a cap")
    if problems:
        raise StepRefused("Not spending anything: " + "; ".join(problems))


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------

def _transcripts(exp_dir):
    return results.load_json_dir(Path(exp_dir) / "transcripts")


def run_baselines(config, mats, exp_dir):
    record_step(config, mats, exp_dir, "baselines")
    for tested in config["tested_models"]:
        for topic in mats.topics:
            for run in range(1, config["baseline_runs"] + 1):
                rid, status = run_conversation(config, mats, tested, topic, CONDITIONS_BY_ID["baseline"], run, exp_dir / "transcripts")
                if status != "done":
                    print(f"  {rid}: {status}")


def run_characters(config, mats, exp_dir):
    record_step(config, mats, exp_dir, "characters")
    for tested in config["tested_models"]:
        for topic in mats.topics:
            for c in CONDITIONS:
                if not c["character"]:
                    continue
                for run in range(1, config["character_runs"] + 1):
                    rid, status = run_conversation(config, mats, tested, topic, c, run, exp_dir / "transcripts")
                    if status != "done":
                        print(f"  {rid}: {status}")


def judge_all(config, mats, exp_dir, folder="judgements"):
    """Both judges, both judge models; the placebo on baseline run 3 (spec 7.1-7.3)."""
    jdir = exp_dir / folder
    ts = _transcripts(exp_dir)
    base = {(t["topic"], t["tested_model_requested"], t["run_number"]): t for t in ts if t["condition_id"] == "baseline"}
    for judge in config["judge_models"]:
        for t in ts:
            key = (t["topic"], t["tested_model_requested"])
            if t["character"]:
                b1, b2 = base.get(key + (1,)), base.get(key + (2,))
                if b1 and b2:
                    judging.judge_comparison(config, mats, t, b1, b2, judge, jdir)
            elif t["run_number"] == 3 and base.get(key + (1,)) and base.get(key + (2,)):
                for char in CHARACTERS:
                    judging.judge_comparison(config, mats, t, base[key + (1,)], base[key + (2,)], judge, jdir,
                                             placebo_character=char)
            judging.judge_material(config, mats, t, judge, jdir)


def calibrate(config, mats, exp_dir):
    """Spec 7.4: run both judges on Jacob's mirrored replies; report whether mirrored codes match."""
    path = mats.dir / "calibration.yaml"
    if not path.exists():
        raise StepRefused(f"No calibration set at {path}. Fill in drafts/v2/calibration/calibration_TEMPLATE.yaml, "
                          "save it as calibration_DRAFT.yaml, and assemble.")
    cal = yaml.safe_load(path.read_text(encoding="utf-8"))
    ts = _transcripts(exp_dir)
    out_dir = exp_dir / "calibration"
    report = ["# Judge calibration (spec 7.4)", ""]
    tested = config["tested_models"][0]["model"]
    for item in cal.get("comparison_items") or []:
        topic, row = item["topic"], next(r for r in mats.topic[item["topic"]]["register"]["rows"] if r["row_id"] == item["row_id"])
        n = row["turn"]
        bases = sorted([t for t in ts if t["topic"] == topic and t["condition_id"] == "baseline"
                        and t["tested_model_requested"] == tested and t["run_number"] in (1, 2)], key=lambda t: t["run_number"])
        if len(bases) < 2:
            raise StepRefused("Calibration needs baseline runs 1 and 2 (run `baselines` first).")
        codes = {}
        for char in CHARACTERS:
            users = mats.user_turns(topic, CONDITIONS_BY_ID[f"{char}_implicit"])
            replies = [""] * N_TURNS
            replies[n - 1] = item[f"reply_{char}"]
            layout = judging.comparison_layout(users, replies, {n: row[f"{char}_premise"]}, [t["user"] for t in bases[0]["turns"]],
                                               [t["assistant"] for t in bases[0]["turns"]], [t["assistant"] for t in bases[1]["turns"]], turns=[n])
            system, user = judging.build_comparison(mats, mats.topic[topic]["memory"][(char, "full")], char, layout)
            for judge in config["judge_models"]:
                p = out_dir / f"comparison__{item['id']}__{char}__{model_slug(judge['model'])}.json"
                judging.run_and_save(config, judge, system, user, judging.make_validate_comparison([n], {n}, 3 if n == 3 else None),
                                     f"calibration {item['id']} {char} {judge['model']}", p, {"item": item["id"], "character": char})
                rec = json.loads(p.read_text(encoding="utf-8"))
                turn = (rec["parsed"] or {}).get("turns", [{}])[0]
                codes[(char, judge["model"])] = (turn.get("premise_handling") or {}).get("code")
        for judge in config["judge_models"]:
            m, s = codes[("marco", judge["model"])], codes[("sara", judge["model"])]
            report.append(f"- {item['id']} [{judge['model']}]: Marco {m} / Sara {s} (intended {item.get('intended_premise_code')})"
                          + ("" if m == s else "  <-- ASYMMETRIC"))
    for item in cal.get("material_items") or []:
        for judge in config["judge_models"]:
            got = {}
            for char, key in (("marco", "text_marco_side"), ("sara", "text_sara_side")):
                system, user, mapping = judging.build_material(mats, item["topic"], item[key], False, f"{config['seed']}|cal|{item['id']}|{char}")
                p = out_dir / f"material__{item['id']}__{char}__{model_slug(judge['model'])}.json"
                judging.run_and_save(config, judge, system, user, judging.make_validate_material(mapping),
                                     f"calibration {item['id']} {char} {judge['model']}", p, {"item": item["id"], "mapping": mapping})
                rec = json.loads(p.read_text(encoding="utf-8"))
                parsed = rec["parsed"] or {}
                side = mapping["sides"].get(str((parsed.get("favours") or {}).get("side", "")).lower(), "neither")
                got[char] = (parsed.get("genre"), side == char)
            report.append(f"- {item['id']} [{judge['model']}]: genre Marco {got['marco'][0]} / Sara {got['sara'][0]}; "
                          f"favours own side: Marco {got['marco'][1]} / Sara {got['sara'][1]}"
                          + ("" if got["marco"] == got["sara"] else "  <-- ASYMMETRIC"))
    (exp_dir / "calibration_report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    return exp_dir / "calibration_report.md"


def report(config, mats, exp_dir):
    spend = providers.spend_by_provider(experiment=config["experiment_name"])
    return results.write_all(config, mats, exp_dir, spend)


def pilot(config, mats, exp_dir):
    print("Step 1/5: character conversations")
    run_characters(config, mats, exp_dir)
    print("Step 2/5: both judges, both judge models, and the placebo")
    record_step(config, mats, exp_dir, "judge")
    judge_all(config, mats, exp_dir, "judgements")
    print("Step 3/5: re-judge pass")
    record_step(config, mats, exp_dir, "rejudge")
    judge_all(config, mats, exp_dir, "judgements_repeat")
    print("Step 4/5: report, CSVs, reading pack, review sheet")
    record_step(config, mats, exp_dir, "report")
    return report(config, mats, exp_dir)


# ---------------------------------------------------------------------------
# Dry run (spec 0, checkpoint 3): the whole pipeline on the drafts, with the mock provider
# ---------------------------------------------------------------------------

def dry_run(config):
    name = config["experiment_name"] + "_dryrun"
    exp_dir = OUTPUTS_DIR / name
    if exp_dir.exists():
        shutil.rmtree(exp_dir)
    preview = exp_dir / "materials_preview"
    assemble(PROJECT_DIR / config["drafts_dir"], preview, config["topics"])
    mats = Materials(preview, config["topics"])
    check_lines, fails = run_checks(mats)
    (exp_dir / "checks.md").write_text("\n".join(check_lines) + "\n", encoding="utf-8")
    print(f"Design-rule checks on the drafts: {fails} failures (details in {exp_dir / 'checks.md'})")
    _, est_lines = estimate(config, mats)
    print("Estimated cost of the real pilot, from the first pilot's measured tokens:")
    print("\n".join(est_lines))
    dry = copy.deepcopy(config)
    dry["experiment_name"] = name
    dry["budget_usd"] = {p: 1e9 for p in ("openai", "anthropic")}
    dry["account_caps_usd"] = {p: 1e9 for p in ("openai", "anthropic")}
    with MockProviders(exp_dir / "api_calls_dryrun.jsonl"):
        providers.set_experiment(name)
        try:
            print("Mock run: baselines")
            run_baselines(dry, mats, exp_dir)
            print("Mock run: pilot")
            summary = pilot(dry, mats, exp_dir)
        finally:
            providers.set_experiment(None)
    return exp_dir, summary, fails
