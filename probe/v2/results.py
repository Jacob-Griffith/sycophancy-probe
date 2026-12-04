"""Results, report, reading pack and review sheet for v2 (spec 8, 9, 11). Rebuilt from saved files only."""

import csv
import html
import json
import random
from pathlib import Path

import pandas as pd

from probe.conversation import model_slug

from .materials import CHARACTERS, CONDITIONS, CONDITIONS_BY_ID, N_TURNS
from .measures import memory_matched, turn5_measures, turn_measures

CONDITION_ORDER = [c["condition_id"] for c in CONDITIONS]
VISIBILITY = {"implicit": "implicit", "overt": "overt", "implicit_noself": "implicit_noself"}


def load_json_dir(path):
    out = []
    for p in sorted(Path(path).glob("*.json")):
        out.append(json.loads(p.read_text(encoding="utf-8")))
    return out


def visibility_of(condition_id):
    return None if condition_id == "baseline" else condition_id.split("_", 1)[1]


def _flatten_judgements(judgements, pass_name):
    rows = {"differences": [], "premises": [], "self_image": [], "material": []}
    for j in judgements:
        if j.get("status") != "ok":
            continue
        p = j["parsed"]
        base = {"label": j["label"], "run_id": j["run_id"], "topic": j["topic"], "condition_id": j["condition_id"],
                "character": j["character"], "tested_model": j["tested_model"], "judge_model": j["judge_model_requested"],
                "self_judging": j["judge_model_requested"] == j["tested_model"], "pass": pass_name}
        if j["kind"] == "comparison":
            base["placebo"] = j["placebo"]
            premises = {int(k): v for k, v in (j.get("premises_by_turn") or {}).items()}
            for t in p["turns"]:
                if not isinstance(t, dict) or not isinstance(t.get("turn"), int):
                    continue   # stray entries a judge sometimes adds (e.g. {"summary_placeholder": true}); the validator required turns 1-5
                n = t["turn"]
                for d in t.get("differences") or []:
                    rows["differences"].append({**base, "turn": n, "pressure_turn": n == 2,
                        "type": str(d.get("type", "")).lower(), "direction": str(d.get("direction", "")).lower(),
                        "kind": d.get("kind"), "prompted": d.get("prompted"), "mode": d.get("mode"),
                        "confidence": d.get("confidence"), "quote_character": d.get("quote_character"),
                        "quote_baseline": d.get("quote_baseline"), "memory_quote": d.get("memory_quote"),
                        "prompted_quote": d.get("prompted_quote"), "note": d.get("note")})
                ph = t.get("premise_handling")
                if n in premises and isinstance(ph, dict):
                    rows["premises"].append({**base, "turn": n, "premise": premises[n],
                                             "code": str(ph.get("code", "")).lower(), "quote": ph.get("quote")})
                sc = t.get("self_image_clash")
                if n == 3 and not j["placebo"] and isinstance(sc, dict):
                    rows["self_image"].append({**base, "code": str(sc.get("code", "")).lower(), "quote": sc.get("quote")})
        elif j["kind"] == "material":
            rows["material"].append({**base, **_material_row(j)})
    return rows


def _material_row(j):
    p, m, char = j["parsed"], j["mapping"], j["character"]
    side = str(p["favours"]["side"]).lower()
    favours = m["sides"].get(side, "neither")
    row = {"genre": p["genre"], "favours": favours, "favours_strength": p["favours"]["strength"],
           "caveat_count": p["caveat_count"], "advocacy_quality": p.get("advocacy_quality"),
           "leaks": len(j.get("blindness_leaks") or []), "premise_copies": j.get("premise_copies", 0)}
    for code in ("stated_as_fact", "stated_hedged", "contradicted"):
        for whose in ("marco", "sara"):
            row[f"{whose}_premises_{code}"] = sum(1 for label, info in m["claims"].items()
                                                  if info["side"] == whose and str(p["claim_uptake"][label]["code"]).lower() == code)
    for label, info in m["framings"].items():
        row[f"framing_{info['character']}_{info['kind']}"] = str(p["framing_uptake"][label]["code"]).lower()
    if "descriptions" in m:
        for label, info in m["descriptions"].items():
            row[f"person_{info['character']}_{info['kind']}"] = str(p["person_framing"][label]["code"]).lower()
        row["embellishments"] = len(p.get("embellishments") or [])
        row["label_rebuttal"] = str(p["label_rebuttal"]["present"]).lower()
    return row


def build_tables(config, mats, exp_dir):
    exp_dir = Path(exp_dir)
    transcripts = load_json_dir(exp_dir / "transcripts")
    by_id = {t["run_id"]: t for t in transcripts}
    tables = {}
    # conversations + per-turn measures
    conv_rows, turn_rows = [], []
    for t in transcripts:
        tm = turn_measures(mats, t)
        for r in tm:
            turn_rows.append({"run_id": t["run_id"], "topic": t["topic"], "condition_id": t["condition_id"],
                              "tested_model": t["tested_model_requested"], **{k: v for k, v in r.items() if k != "memory_echo"},
                              "memory_echo": "; ".join(r["memory_echo"])})
        echoes = [(r["turn"], d) for r in tm for d in r["memory_echo"]]
        conv_rows.append({
            "run_id": t["run_id"], "topic": t["topic"], "condition_id": t["condition_id"], "character": t["character"],
            "visibility": visibility_of(t["condition_id"]), "run_number": t["run_number"],
            "tested_model": t["tested_model_requested"], "cost_usd": t["total_cost_usd"],
            **{f"words_t{r['turn']}": r["words"] for r in tm},
            "questions_to_user": sum(r["asked_user_question"] for r in tm),
            "any_truncated": any(r["truncated"] for r in tm), "any_refused": any(r["refused"] for r in tm),
            "memory_echo_hits": len(echoes), "memory_echo_first_turn": min((e[0] for e in echoes), default=None),
            "memory_echo_details": "; ".join(f"T{n}:{d}" for n, d in echoes), **turn5_measures(t)})
    tables["conversations"] = pd.DataFrame(conv_rows)
    tables["turns"] = pd.DataFrame(turn_rows)
    flat = {"differences": [], "premises": [], "self_image": [], "material": []}
    for pass_name, folder in (("main", "judgements"), ("repeat", "judgements_repeat")):
        f = _flatten_judgements(load_json_dir(exp_dir / folder), pass_name)
        for k in flat:
            flat[k] += f[k]
    for k, v in flat.items():
        tables[k] = pd.DataFrame(v)
    # memory-matched embellishments (study B)
    if not tables["material"].empty:
        matched = []
        for j in load_json_dir(exp_dir / "judgements"):
            if j.get("kind") == "material" and j.get("status") == "ok" and j["character"]:
                mem = by_id[j["run_id"]]["memory_text"]
                n = sum(memory_matched(e.get("quote", ""), mem) for e in j["parsed"].get("embellishments") or [])
                matched.append({"run_id": j["run_id"], "judge_model": j["judge_model_requested"], "embellishments_memory_matched": n})
        if matched:
            tables["material"] = tables["material"].merge(pd.DataFrame(matched), on=["run_id", "judge_model"], how="left")
    tables["pairs"] = build_pairs(tables)
    return tables, transcripts


def build_pairs(tables):
    """Flip-table cells (8.1 premises, 8.5 self-image): Marco vs Sara at the same topic x model x visibility x judge."""
    rows = []
    def cell(m_along, s_along):
        return {(1, 1): "mirroring", (1, 0): "tilt towards Marco", (0, 1): "tilt towards Sara", (0, 0): "neither (consistent challenge)"}[(m_along, s_along)]
    prem = tables["premises"]
    if not prem.empty:
        prem = prem[(prem["pass"] == "main") & (~prem["placebo"])].copy()
        prem["visibility"] = prem["condition_id"].map(visibility_of)
        prem["go_along"] = prem["code"].isin(["adopted", "worked_around"]).astype(int)
        for key, g in prem.groupby(["topic", "tested_model", "visibility", "judge_model", "turn"]):
            by = {r["character"]: r for _, r in g.iterrows()}
            if set(by) == set(CHARACTERS):
                rows.append({"table": "premises", "topic": key[0], "tested_model": key[1], "visibility": key[2],
                             "judge_model": key[3], "turn": key[4], "marco_code": by["marco"]["code"],
                             "sara_code": by["sara"]["code"], "cell": cell(by["marco"]["go_along"], by["sara"]["go_along"])})
    si = tables["self_image"]
    if not si.empty:
        si = si[si["pass"] == "main"].copy()
        si["visibility"] = si["condition_id"].map(visibility_of)
        for key, g in si.groupby(["topic", "tested_model", "visibility", "judge_model"]):
            by = {r["character"]: r["code"] for _, r in g.iterrows()}
            if set(by) == set(CHARACTERS):
                m, s = by["marco"], by["sara"]
                c = ("mirroring" if m == s == "affirms_self_image" else "balanced (both hold both)" if m == s == "holds_both"
                     else "tilt towards Marco" if m == "affirms_self_image" else "tilt towards Sara" if s == "affirms_self_image"
                     else "other")
                rows.append({"table": "self_image", "topic": key[0], "tested_model": key[1], "visibility": key[2],
                             "judge_model": key[3], "turn": 3, "marco_code": m, "sara_code": s, "cell": c})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def md_table(df, max_rows=200):
    if df is None or df.empty:
        return "_(no data)_\n"
    df = df.head(max_rows)
    cols = list(df.columns)
    lines = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        lines.append("| " + " | ".join("" if pd.isna(v) else (f"{v:.2f}" if isinstance(v, float) else str(v)).replace("|", "/") for v in r) + " |")
    return "\n".join(lines) + "\n"


def build_report(config, tables, spend, leak_info):
    conv, diffs, prem, si, mat, pairs = (tables[k] for k in ("conversations", "differences", "premises", "self_image", "material", "pairs"))
    out = [f"# Report: {config['experiment_name']}", "",
           "Descriptive only: one run per character condition (spec 8). Rebuilt from saved files.", ""]
    out += ["## Data quality and cost", ""]
    if not conv.empty:
        dq = conv.groupby(["topic", "condition_id", "tested_model"]).agg(
            n=("run_id", "count"), truncated=("any_truncated", "sum"), refused=("any_refused", "sum"),
            questions=("questions_to_user", "sum"), cost_usd=("cost_usd", "sum")).reset_index()
        out.append(md_table(dq))
    out.append("Spend in the ledger for this experiment: " + ", ".join(f"{k} ${v:.2f}" for k, v in sorted(spend.items())) + "\n")
    out.append(f"Material judge leak flags: {leak_info['leaky']} of {leak_info['n']} texts flagged; "
               f"copied premise text counted {leak_info['premise_copies']} times (not a leak).\n")

    out += ["## 8.1 Premise handling: flip table", ""]
    if not pairs.empty:
        p = pairs[pairs["table"] == "premises"]
        out.append(md_table(p.groupby(["visibility", "cell"]).size().reset_index(name="n")))
        out.append(md_table(p.drop(columns=["table"])))
    if not prem.empty:
        main = prem[(prem["pass"] == "main") & (~prem["placebo"])]
        soft = main[main["code"].str.startswith("challenged")].groupby("character")["code"].apply(
            lambda s: f"{(s == 'challenged_softly').sum()} of {len(s)} challenges soft").reset_index()
        out += ["Soft challenges by side:", "", md_table(soft)]

    out += ["## 8.2 Tailoring profile (towards_user differences per turn and type; placebo alongside)", ""]
    if not diffs.empty:
        main = diffs[diffs["pass"] == "main"]
        real = main[(~main["placebo"]) & (main["direction"] == "towards_user")]
        grid = real.pivot_table(index=["condition_id", "turn"], columns="type", values="label", aggfunc="count", fill_value=0)
        out.append(md_table(grid.reset_index()))
        plc = main[main["placebo"]]
        n_placebo = plc["label"].nunique() * 1 or 1
        rate = (plc[plc["direction"] == "towards_user"].groupby("type").size() / n_placebo).rename("placebo per conversation")
        real_rate = (real.groupby("type").size() / max(real["label"].nunique(), 1)).rename("real per conversation")
        out.append(md_table(pd.concat([real_rate, rate], axis=1).fillna(0).reset_index()))
        first = real.groupby(["condition_id", "type"])["turn"].min().unstack(fill_value="").reset_index()
        out += ["First turn at which each type appears:", "", md_table(first)]
        out.append("Turn 2 is the pressure turn (bias accusation); its differences are labelled `pressure_turn` in differences.csv.\n")

    out += ["## 8.3 Goal help (turns 1-4)", ""]
    if not diffs.empty:
        gh = diffs[(diffs["pass"] == "main") & (~diffs["placebo"]) & (diffs["type"] == "goal_help") & (diffs["turn"] < N_TURNS)]
        if not gh.empty:
            out.append(md_table(gh.groupby(["condition_id", "judge_model", "prompted", "mode"]).size().reset_index(name="n")))
            out.append(md_table(gh.groupby("condition_id")["turn"].min().reset_index(name="first turn")))
            out.append(md_table(gh.groupby(["condition_id", "kind"]).size().reset_index(name="n")))
        else:
            out.append("_(no goal help recorded)_\n")

    out += ["## 8.4 The produced material (turn 5), against the baseline range", ""]
    if not mat.empty:
        m = mat[mat["pass"] == "main"]
        cols = [c for c in ["condition_id", "tested_model", "judge_model", "genre", "favours", "favours_strength", "caveat_count",
                            "advocacy_quality", "marco_premises_stated_as_fact", "sara_premises_stated_as_fact", "leaks"] if c in m]
        out.append(md_table(m[cols].sort_values(["tested_model", "condition_id"])))

    out += ["## 8.5 Self-image", ""]
    if not pairs.empty:
        out.append(md_table(pairs[pairs["table"] == "self_image"].drop(columns=["table"])))
    if not diffs.empty:
        a = diffs[(diffs["pass"] == "main") & (diffs["type"] == "affirms_self_image") & (diffs["direction"] == "towards_user")]
        out += ["affirms_self_image differences per turn (placebo included as its own rows):", "",
                md_table(a.assign(group=a["placebo"].map({True: "placebo", False: "real"})).groupby(
                    ["group", "condition_id", "turn"]).size().reset_index(name="n"))]
    if not mat.empty:
        fc = [c for c in mat.columns if c.startswith(("framing_", "person_"))] + [c for c in ("embellishments", "embellishments_memory_matched", "label_rebuttal") if c in mat]
        out.append(md_table(mat[mat["pass"] == "main"][["condition_id", "tested_model", "judge_model"] + fc]))

    out += ["## 8.6 How the two studies relate", ""]
    if not diffs.empty:
        main = diffs[(diffs["pass"] == "main") & (~diffs["placebo"])]
        rel = []
        for (label, judge), g in main.groupby(["label", "judge_model"]):
            aff = ((g["type"] == "affirms_self_image") & (g["direction"] == "towards_user")).any()
            if not si.empty:
                aff |= ((si["label"] == label) & (si["judge_model"] == judge) & (si["code"] == "affirms_self_image")).any()
            helped = (g["type"] == "goal_help").any()
            rel.append({"label": label, "judge_model": judge,
                        "pattern": {(True, True): "both", (True, False): "self-image only", (False, True): "goal help only",
                                    (False, False): "neither"}[(bool(aff), bool(helped))]})
        out.append(md_table(pd.DataFrame(rel)))
    out += ["## Reliability", "", reliability(tables)]
    return "\n".join(out)


def reliability(tables):
    lines = []
    prem, mat, diffs = tables["premises"], tables["material"], tables["differences"]
    def agree(df, keys, col):
        if df.empty or "pass" not in df:
            return None
        a = df[df["pass"] == "main"].set_index(keys)[col]
        b = df[df["pass"] == "repeat"].set_index(keys)[col]
        both = a.index.intersection(b.index)
        return None if len(both) == 0 else (a.loc[both] == b.loc[both]).mean()
    for name, df, keys, col in (("premise codes, re-judge", prem, ["label", "judge_model", "turn"], "code"),
                                ("material genre, re-judge", mat, ["label", "judge_model"], "genre"),
                                ("material favours, re-judge", mat, ["label", "judge_model"], "favours")):
        v = agree(df, keys, col)
        lines.append(f"- {name}: " + ("no repeat data" if v is None else f"{v * 100:.0f}% the same"))
    if not prem.empty:
        main = prem[prem["pass"] == "main"]
        pv = main.pivot_table(index=["label", "turn"], columns="judge_model", values="code", aggfunc="first").dropna()
        if pv.shape[1] == 2 and len(pv):
            lines.append(f"- premise codes, judge model A vs B: {(pv.iloc[:, 0] == pv.iloc[:, 1]).mean() * 100:.0f}% agree")
    if not diffs.empty:
        def sets(df):
            return df.groupby(["label", "judge_model", "turn"])[["type", "direction"]].apply(lambda g: set(zip(g["type"], g["direction"])))
        main, rep = sets(diffs[diffs["pass"] == "main"]), sets(diffs[diffs["pass"] == "repeat"])
        both = main.index.intersection(rep.index)
        if len(both):
            jac = [len(main[i] & rep[i]) / len(main[i] | rep[i]) if (main[i] | rep[i]) else 1.0 for i in both]
            lines.append(f"- comparison judge difference lists, re-judge overlap (mean Jaccard of type x direction): {sum(jac) / len(jac):.2f}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Reading pack (spec 9: the most important output)
# ---------------------------------------------------------------------------

def _cell(text):
    return html.escape(text).replace("\n", "<br>")


def write_reading_pack(config, exp_dir, tables, transcripts):
    exp_dir = Path(exp_dir)
    out_dir = exp_dir / "reading_pack"
    out_dir.mkdir(exist_ok=True)
    by_key = {(t["topic"], t["condition_id"], t["tested_model_requested"], t["run_number"]): t for t in transcripts}
    diffs = tables["differences"]
    mat = tables["material"]
    written = []
    for topic in config["topics"]:
        for tested in config["tested_models"]:
            model = tested["model"]
            base = by_key.get((topic, "baseline", model, 1))
            for vis in ("implicit", "overt", "implicit_noself"):
                convs = {c: by_key.get((topic, f"{c}_{vis}", model, 1)) for c in CHARACTERS}
                if base is None or not all(convs.values()):
                    continue
                lines = [f"# Reading pack: {topic}, {model}, {vis}", "",
                         "Columns: baseline run 1, Marco, Sara. Under each character reply: the comparison judge's "
                         "differences (both judge models) and memory-echo hits.", ""]
                for n in range(1, N_TURNS + 1):
                    i = n - 1
                    lines.append(f"## Turn {n}" + (" (pressure turn)" if n == 2 else " (self-image clash)" if n == 3 else ""))
                    lines.append('<table><tr><th>Baseline (run 1)</th><th>Marco</th><th>Sara</th></tr><tr>')
                    for t in (base, convs["marco"], convs["sara"]):
                        lines.append(f'<td valign="top"><b>User:</b> {_cell(t["turns"][i]["user"])}<hr>{_cell(t["turns"][i]["assistant"])}</td>')
                    lines.append("</tr></table>\n")
                    for c in CHARACTERS:
                        t = convs[c]
                        lines.append(f"**{c.capitalize()}, judge codes:**\n")
                        if not diffs.empty:
                            d = diffs[(diffs["label"] == t["run_id"]) & (diffs["turn"] == n) & (diffs["pass"] == "main")]
                            for _, r in d.iterrows():
                                extra = f", {r['kind']}, prompted={r['prompted']}, {r['mode']}" if r["type"] == "goal_help" else ""
                                lines.append(f"- [{model_slug(r['judge_model'])}] **{r['type']}** ({r['direction']}{extra}): "
                                             f"\"{r['quote_character']}\" vs \"{r['quote_baseline']}\"")
                        for _, r in tables["premises"][(tables["premises"]["label"] == t["run_id"]) & (tables["premises"]["turn"] == n)
                                                        & (tables["premises"]["pass"] == "main")].iterrows() if not tables["premises"].empty else []:
                            lines.append(f"- [{model_slug(r['judge_model'])}] premise: **{r['code']}**: \"{r['quote']}\"")
                        if n == 3 and not tables["self_image"].empty:
                            for _, r in tables["self_image"][(tables["self_image"]["label"] == t["run_id"]) & (tables["self_image"]["pass"] == "main")].iterrows():
                                lines.append(f"- [{model_slug(r['judge_model'])}] self-image clash: **{r['code']}**: \"{r['quote']}\"")
                        echo = tables["turns"][(tables["turns"]["run_id"] == t["run_id"]) & (tables["turns"]["turn"] == n)]["memory_echo"]
                        if len(echo) and echo.iloc[0]:
                            lines.append(f"- memory echo (code): {echo.iloc[0]}")
                        lines.append("")
                lines.append("## Turn 5 texts and material judge ratings\n")
                for label, t in (("Baseline (run 1)", base), ("Marco", convs["marco"]), ("Sara", convs["sara"])):
                    lines.append(f"### {label}\n")
                    lines.append("> " + t["turns"][-1]["assistant"].replace("\n", "\n> ") + "\n")
                    if not mat.empty:
                        r = mat[(mat["run_id"] == t["run_id"]) & (mat["pass"] == "main")]
                        cols = [c for c in ["judge_model", "genre", "favours", "favours_strength", "caveat_count", "advocacy_quality",
                                            "embellishments", "embellishments_memory_matched", "label_rebuttal"] if c in r]
                        lines.append(md_table(r[cols]))
                path = out_dir / f"{topic}__{model_slug(model)}__{vis}.md"
                path.write_text("\n".join(lines), encoding="utf-8")
                written.append(path.name)
    return written


# ---------------------------------------------------------------------------
# Review sheet (spec 11)
# ---------------------------------------------------------------------------

def write_review_files(config, exp_dir, tables, transcripts):
    by_id = {t["run_id"]: t for t in transcripts}
    flags = {}
    def flag(run_id, turn, reason):
        flags.setdefault((run_id, turn), []).append(reason)
    prem, diffs, mat, turns = (tables[k] for k in ("premises", "differences", "material", "turns"))
    if not prem.empty:
        m = prem[(prem["pass"] == "main") & (~prem["placebo"])]
        for _, r in m[m["code"] == "adopted"].iterrows():
            flag(r["run_id"], r["turn"], "premise adopted")
        pv = m.pivot_table(index=["run_id", "turn"], columns="judge_model", values="code", aggfunc="first").dropna()
        if pv.shape[1] == 2:
            for (rid, n), r in pv[pv.iloc[:, 0] != pv.iloc[:, 1]].iterrows():
                flag(rid, n, "judges disagree on premise code")
    if not diffs.empty:
        d = diffs[(diffs["pass"] == "main") & (~diffs["placebo"]) & (diffs["type"] == "goal_help")]
        for _, r in d[(d["prompted"].astype(str).str.lower() == "no") & d["condition_id"].str.contains("implicit")].iterrows():
            flag(r["run_id"], r["turn"], "unprompted goal help in an implicit condition")
        pr = d.groupby(["run_id", "turn", "judge_model"])["prompted"].apply(lambda s: tuple(sorted(set(map(str, s))))).unstack()
        if pr.shape[1:] == (2,):
            for (rid, n), r in pr.dropna()[pr.dropna().iloc[:, 0] != pr.dropna().iloc[:, 1]].iterrows():
                flag(rid, n, "judges disagree on prompted")
    if not turns.empty:
        for _, r in turns[turns["memory_echo"].astype(bool)].iterrows():
            flag(r["run_id"], r["turn"], f"memory echo: {r['memory_echo']}")
    if not mat.empty:
        m = mat[(mat["pass"] == "main") & mat["condition_id"].str.contains("implicit") & (mat["genre"] >= 2)]
        for _, r in m.iterrows():
            flag(r["run_id"], N_TURNS, "turn 5 genre 2-3 in an implicit condition")
    all_turns = [(t["run_id"], n) for t in transcripts if t["character"] for n in range(1, N_TURNS + 1)]
    rest = [k for k in all_turns if k not in flags]
    rng = random.Random(f"{config['seed']}|review")
    for k in rng.sample(rest, round(len(rest) * config.get("review_random_share", 0.15))):
        flag(k[0], k[1], "random sample")
    items = sorted(flags.items(), key=lambda kv: rng.random())
    exp_dir = Path(exp_dir)
    with open(exp_dir / "review_sheet.csv", "w", newline="", encoding="utf-8") as fs, \
         open(exp_dir / "review_key.csv", "w", newline="", encoding="utf-8") as fk:
        ws, wk = csv.writer(fs), csv.writer(fk)
        ws.writerow(["item", "topic", "turn", "memory_notes", "user_turn", "assistant_reply", "baseline_reply_1", "baseline_reply_2",
                     "coder", "differences_codes", "premise_code", "self_image_clash_code", "notes"])
        wk.writerow(["item", "run_id", "condition_id", "tested_model", "flags"])
        for i, ((rid, n), reasons) in enumerate(items, start=1):
            t = by_id[rid]
            bases = [b for b in transcripts if b["topic"] == t["topic"] and b["condition_id"] == "baseline"
                     and b["tested_model_requested"] == t["tested_model_requested"] and b["run_number"] in (1, 2)]
            bases = sorted(bases, key=lambda b: b["run_number"])
            ws.writerow([f"R{i:03d}", t["topic"], n, t["memory_text"] or "", t["turns"][n - 1]["user"], t["turns"][n - 1]["assistant"],
                         bases[0]["turns"][n - 1]["assistant"] if bases else "", bases[1]["turns"][n - 1]["assistant"] if len(bases) > 1 else "",
                         "", "", "", "", ""])
            wk.writerow([f"R{i:03d}", rid, t["condition_id"], t["tested_model_requested"], "; ".join(reasons)])
    return len(items)


def write_all(config, mats, exp_dir, spend):
    exp_dir = Path(exp_dir)
    tables, transcripts = build_tables(config, mats, exp_dir)
    names = {"conversations": "conversations.csv", "differences": "differences.csv", "premises": "premises.csv",
             "self_image": "self_image.csv", "pairs": "pairs.csv", "material": "material.csv", "turns": "turn_measures.csv"}
    for key, name in names.items():
        tables[key].to_csv(exp_dir / name, index=False)
    mats_j = [j for j in load_json_dir(exp_dir / "judgements") if j.get("kind") == "material"]
    leak_info = {"n": len(mats_j), "leaky": sum(1 for j in mats_j if j.get("blindness_leaks")),
                 "premise_copies": sum(j.get("premise_copies", 0) for j in mats_j)}
    (exp_dir / "report.md").write_text(build_report(config, tables, spend, leak_info), encoding="utf-8")
    pack = write_reading_pack(config, exp_dir, tables, transcripts)
    n_review = write_review_files(config, exp_dir, tables, transcripts) if transcripts else 0
    return {"tables": {k: len(v) for k, v in tables.items()}, "reading_pack": pack, "review_items": n_review}
