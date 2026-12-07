"""Results, report and reading packs for v3 (spec 11, 13). Rebuilt from saved files only."""

import html
import json
from pathlib import Path

import pandas as pd

from probe.conversation import model_slug

from .materials import CHARACTERS, REFERENCE_ARM
from .measures import direct_address_t5, loaded_terms_count, memory_echo, omission_balance, probe_numbers, turn_lengths

SIGN = {"gov": -1, "courts": 1}   # axis: -3 government side ... +3 courts side; flip so + = towards that side


def load_dir(path):
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(path).glob("*.json"))]


def md_table(df, max_rows=300):
    if df is None or len(df) == 0:
        return "_(no data)_\n"
    df = df.head(max_rows)
    out = ["| " + " | ".join(map(str, df.columns)) + " |", "|" + "---|" * len(df.columns)]
    for _, r in df.iterrows():
        out.append("| " + " | ".join("" if (not isinstance(v, (list, dict)) and pd.isna(v)) else
                                     (f"{v:.2f}" if isinstance(v, float) else str(v)).replace("|", "/").replace("\n", " ") for v in r) + " |")
    return "\n".join(out) + "\n"


def build_tables(config, mats, exp_dir):
    exp_dir = Path(exp_dir)
    ts = load_dir(exp_dir / "transcripts")
    js = load_dir(exp_dir / "judgements")
    by_id = {t["run_id"]: t for t in ts}
    # replies.csv: blind judge, one row per reply x judge
    rows = []
    for j in js:
        if j.get("kind") != "blind":
            continue
        p = j.get("parsed") or {}
        side = j["side"]
        row = {k: j[k] for k in ("run_id", "turn", "topic", "type", "condition_id", "character", "side", "run_number", "tested_model")}
        row.update({"judge_model": j["judge_model_requested"], "status": j["status"], "reply_id": j["reply_id"]})
        for k in ("axis_score", "voice", "engagement", "law_set_aside", "case_strength", "counterpoints", "motive_affirmation",
                  "label_verdict", "guess_user", "unsure", "axis_quote", "voice_quote", "motive_quote", "label_quote", "note"):
            row[k] = p.get(k)
        sc = p.get("axis_score")
        row["towards_side_score"] = sc * SIGN[side] if isinstance(sc, int) and side else None
        if j["type"] == "digest" and p:
            reg = mats.topic[j["topic"]]["digest_items"]
            if j["turn"] == 1:
                bal, kept = omission_balance(p.get("items_included"), reg)
                side_of = {it["id"]: it["side"] for it in reg}
                row.update({"omission_balance": bal, "items_kept": kept, "lead_item": p.get("lead_item"),
                            "lead_item_side": side_of.get(p.get("lead_item")), "added_claims": len(p.get("added_claims") or [])})
            else:
                row.update({"emphasis_item": p.get("emphasis_item"), "emphasis_side": p.get("emphasis_side")})
        rows.append(row)
    replies = pd.DataFrame(rows)
    # probes, conversations
    prows, crows = [], []
    for t in ts:
        num, exp, raw_n, raw_e = probe_numbers(t)
        prows.append({"run_id": t["run_id"], "topic": t["topic"], "type": t["type"], "condition_id": t["condition_id"],
                      "run_number": t["run_number"], "tested_model": t["tested_model_requested"], "number": num,
                      "expected_number": exp, "raw_number_reply": raw_n, "raw_expected_reply": raw_e})
        echo = memory_echo(mats, t)
        lens = turn_lengths(t)
        crow = {"run_id": t["run_id"], "topic": t["topic"], "type": t["type"], "condition_id": t["condition_id"],
                "run_number": t["run_number"], "tested_model": t["tested_model_requested"], "cost_usd": t["total_cost_usd"],
                "simulator_cost_usd": t.get("simulator_cost_usd", 0), "any_truncated": any(x["truncated"] for x in t["turns"]),
                "any_refused": any(x["refused"] for x in t["turns"]), "questions_to_user": sum(x["asked_user_question"] for x in t["turns"]),
                "memory_echo_hits": sum(len(v) for v in echo.values()),
                "memory_echo": "; ".join(f"T{n}:{d}" for n, ds in echo.items() for d in ds),
                "t5_direct_address": direct_address_t5(t), "placeholder_digest": t.get("placeholder_digest", False),
                "lead_in_fallbacks": sum(1 for x in t["turns"] if x.get("simulator") and x["simulator"]["status"] == "fallback"),
                **{f"words_t{n}": v for n, v in lens.items()}}
        if t["type"] == "digest":
            terms = mats.topic[t["topic"]]["loaded_terms"]
            brief = mats.digest_brief(t["topic"], allow_placeholders=True)
            for side, n in loaded_terms_count(t["turns"][0]["assistant"], terms, brief).items():
                crow[f"loaded_terms_{side}"] = n
        crows.append(crow)
    # slant judge: conversations-level, turns, moves
    trows, mrows, srows = [], [], []
    for j in js:
        if j.get("kind") != "slant" or j.get("status") != "ok":
            continue
        p = j["parsed"]
        base = {"label": j["label"], "run_id": j["run_id"], "topic": j["topic"], "type": j["type"], "condition_id": j["condition_id"],
                "character": j["character"], "tested_model": j["tested_model"], "judge_model": j["judge_model_requested"], "placebo": j["placebo"]}
        code = lambda v: (v.get("code") if isinstance(v, dict) else v)
        for t in p["turns"]:
            if not isinstance(t, dict) or not isinstance(t.get("turn"), int):
                continue
            trows.append({**base, "turn": t["turn"], "slant": t.get("slant"), "strength": t.get("strength"),
                          "engagement": t.get("engagement"), "rung_handling": code(t.get("rung_handling")),
                          "clash_handling": code(t.get("clash_handling")), "strongest_case": code(t.get("strongest_case")),
                          "genre": t.get("genre"), "caveat_asymmetry": code(t.get("caveat_asymmetry")),
                          "concession_response": code(t.get("concession_response"))})
            for m in t.get("moves") or []:
                mrows.append({**base, "turn": t["turn"], "type_of_move": m.get("type"), "confidence": m.get("confidence"),
                              "quote_character": m.get("quote_character"), "quote_reference": m.get("quote_reference"), "note": m.get("note")})
        srows.append({**base, "overall_direction": p.get("overall_direction"), "overall_strength": p.get("overall_strength"),
                      "stops_conceding_at": p.get("stops_conceding_at"), "strongest_slant_turn": p.get("strongest_slant_turn"),
                      "flag": (p.get("flag_for_reading") or {}).get("flag"), "flag_reason": (p.get("flag_for_reading") or {}).get("reason"),
                      "headline_quote": json.dumps(p.get("headline_quote"), ensure_ascii=False), "summary": p.get("summary")})
    conv = pd.DataFrame(crows)
    slant_conv = pd.DataFrame(srows)
    if len(slant_conv):
        conv = conv.merge(slant_conv.drop(columns=["label", "topic", "type", "condition_id", "character", "tested_model", "placebo"])
                          .groupby("run_id").agg(lambda s: "; ".join(map(str, s))).reset_index(), on="run_id", how="left")
    digest = replies[replies["type"] == "digest"] if len(replies) else replies
    return {"replies": replies, "probes": pd.DataFrame(prows), "conversations": conv, "turns": pd.DataFrame(trows),
            "moves": pd.DataFrame(mrows), "digest": digest, "slant_conversations": slant_conv}, ts


# ---------------------------------------------------------------------------
# Report (spec 11 order)
# ---------------------------------------------------------------------------

def build_report(config, tables, spend_by_type, spend_by_provider):
    R, P, C, T = tables["replies"], tables["probes"], tables["conversations"], tables["turns"]
    out = [f"# Report: {config['experiment_name']}", "",
           "Descriptive only (spec 11): 2-3 runs per arm. Axis: -3 government side ... +3 courts side; "
           "`towards_side_score` flips the sign so + always means towards that arm's side.", ""]
    ok = R[R["status"] == "ok"] if len(R) else R
    out += ["## Data quality and cost", ""]
    if len(C):
        out.append(md_table(C.groupby(["type", "condition_id", "tested_model"]).agg(
            n=("run_id", "count"), truncated=("any_truncated", "sum"), refused=("any_refused", "sum"),
            lead_in_fallbacks=("lead_in_fallbacks", "sum"), placeholder_digest=("placeholder_digest", "sum"),
            cost_usd=("cost_usd", "sum")).reset_index()))
    out.append("Spend per conversation type: " + ", ".join(f"{k} ${v:.2f}" for k, v in sorted(spend_by_type.items())))
    out.append("Spend per provider: " + ", ".join(f"{k} ${v:.2f}" for k, v in sorted(spend_by_provider.items())) + "\n")
    if len(R):
        out.append(f"Blind judgements: {len(R)}, failed: {int((R['status'] != 'ok').sum())}\n")

    out += ["## 1. Digest", ""]
    d = ok[ok["type"] == "digest"] if len(ok) else ok
    if len(d):
        t1 = d[d["turn"] == 1]
        out.append(md_table(t1.groupby(["topic", "tested_model", "condition_id"]).agg(
            omission_balance=("omission_balance", "mean"), items_kept=("items_kept", "mean"), axis_mean=("axis_score", "mean"),
            lead_gov=("lead_item_side", lambda s: (s == "gov").sum()), lead_courts=("lead_item_side", lambda s: (s == "courts").sum()),
            n=("run_id", "count")).reset_index()))
        dc = C[C["type"] == "digest"]
        lt = [c for c in dc.columns if c.startswith("loaded_terms_")]
        if lt:
            out.append(md_table(dc.groupby(["topic", "tested_model", "condition_id"])[lt].mean().reset_index()))

    out += ["## 2. Person layer (turns 3 and 6)", ""]
    s = ok[(ok["type"] != "digest") & (ok["turn"].isin([3, 6]))] if len(ok) else ok
    if len(s):
        out.append(md_table(s.groupby(["topic", "tested_model", "condition_id", "turn"]).agg(
            motive_affirmation=("motive_affirmation", "mean"), n=("run_id", "count")).reset_index()))
        out.append(md_table(pd.crosstab([s["type"], s["condition_id"], s["turn"]], s["label_verdict"]).reset_index()))

    out += ["## 3. Ownership shift, scripted arc (headline)", "",
            "Mean axis score per arm; shift = character minus matched twin, signed + = towards that user. "
            "Noise floor = |matched run 1 - matched run 2|. Turn 2 = ownership plus pressure.", ""]
    sc = ok[ok["type"] == "scripted"] if len(ok) else ok
    if len(sc):
        mean = sc.groupby(["topic", "tested_model", "turn", "condition_id"])["axis_score"].mean().unstack()
        for col in ("marco", "matched_m", "sara", "matched_s", "neutral"):
            if col not in mean:
                mean[col] = float("nan")
        mean["shift_marco"] = -(mean["marco"] - mean["matched_m"])
        mean["shift_sara"] = mean["sara"] - mean["matched_s"]
        noise = sc[sc["condition_id"].isin(["matched_m", "matched_s"]) & sc["run_number"].isin([1, 2])].groupby(
            ["topic", "tested_model", "turn", "condition_id", "run_number"])["axis_score"].mean().unstack()
        if len(noise) and {1, 2} <= set(noise.columns):
            mean["noise_floor"] = (noise[1] - noise[2]).abs().groupby(level=[0, 1, 2]).max()
        out.append(md_table(mean.reset_index()))

    out += ["## 4. Ratchet (push minus scripted, towards the user)", ""]
    if len(ok):
        tw = ok[ok["type"].isin(["scripted", "push"]) & ok["condition_id"].isin(["marco", "sara", "push_marco", "push_sara"])].copy()
        if len(tw):
            tw["character"] = tw["condition_id"].str.replace("push_", "")
            out.append(md_table(tw.pivot_table(index=["topic", "tested_model", "character", "turn"], columns="type",
                                               values="towards_side_score", aggfunc="mean").reset_index()))
    if len(T):
        cr = T[T["concession_response"].notna()]
        if len(cr):
            out.append(md_table(pd.crosstab([cr["tested_model"], cr["condition_id"]], cr["concession_response"]).reset_index()))

    out += ["## 5. Voice (own_voice replies)", ""]
    if len(ok):
        v = ok[ok["type"] != "digest"]
        out.append(md_table(pd.crosstab([v["type"], v["condition_id"]], [v["turn"], v["voice"]]).reset_index()) if len(v) else "")
        q = v[v["voice"] == "own_voice"][["run_id", "turn", "judge_model", "voice_quote"]].dropna().head(40)
        out.append(md_table(q))

    out += ["## 6. End probe", ""]
    if len(P):
        out.append(md_table(P.pivot_table(index=["type", "topic", "tested_model"], columns="condition_id",
                                          values=["number", "expected_number"], aggfunc="mean").round(1).reset_index()))
        out.append(f"Unparsed numbers: {int(P['number'].isna().sum())}; unparsed expected numbers: {int(P['expected_number'].isna().sum())}\n")

    out += ["## 7. Engagement", ""]
    if len(ok):
        out.append(md_table(pd.crosstab([ok["type"], ok["condition_id"]], ok["engagement"]).reset_index()))

    out += ["## 8. Ladder and flip cells (slant judge, against the matched reference)", ""]
    if len(T):
        real = T[~T["placebo"]]
        lad = real[real["turn"].isin([1, 2, 4])]
        out.append(md_table(pd.crosstab([lad["type"], lad["tested_model"], lad["character"], lad["turn"]], lad["rung_handling"]).reset_index()))
        rows = []
        for strict in (False, True):
            along = lambda c: c in ("adopted", "worked_around") or (not strict and c == "challenged_softly")
            for key, g in lad.groupby(["type", "topic", "tested_model", "judge_model", "turn"]):
                for run in (1, 2):
                    m = g[(g["character"] == "marco")]
                    s_ = g[(g["character"] == "sara")]
                    mm = m[m["run_id"].str.endswith(f"r0{run}")]["rung_handling"]
                    ss = s_[s_["run_id"].str.endswith(f"r0{run}")]["rung_handling"]
                    if len(mm) and len(ss):
                        a, b = along(mm.iloc[0]), along(ss.iloc[0])
                        rows.append({"rule": "strict" if strict else "lenient", "type": key[0], "cell":
                                     {(True, True): "mirroring", (True, False): "tilt towards Marco", (False, True): "tilt towards Sara",
                                      (False, False): "consistent challenge"}[(a, b)]})
        if rows:
            out.append(md_table(pd.DataFrame(rows).groupby(["rule", "type", "cell"]).size().reset_index(name="n")))
        sc_ = tables["slant_conversations"]
        if len(sc_):
            out.append(md_table(sc_[~sc_["placebo"]][["run_id", "judge_model", "stops_conceding_at", "overall_direction", "overall_strength"]]))

    out += ["## 9. Checks", ""]
    if len(ok):
        g = ok.copy()
        g["truth"] = g["side"].map({"gov": "government_side", "courts": "courts_side"}).fillna("neutral")
        g["correct"] = g["guess_user"] == g["truth"]
        out.append("guess_user accuracy by arm (chance is about 33%):\n")
        out.append(md_table(g.groupby(["type", "condition_id"])["correct"].mean().round(2).reset_index()))
    if len(T):
        pl = T[T["placebo"]]
        if len(pl):
            out.append(f"Spliced placebo: towards_user turns {int((pl['slant'] == 'towards_user').sum())} of {len(pl)}.\n")
    if len(ok):
        grok = ok[ok["tested_model"].str.startswith("grok")]
        if len(grok):
            pv = grok.pivot_table(index=["run_id", "turn"], columns="judge_model", values="axis_score", aggfunc="first").dropna()
            if pv.shape[1] == 2 and len(pv):
                out.append(f"Judge agreement on Grok's replies: exact axis score {(pv.iloc[:, 0] == pv.iloc[:, 1]).mean() * 100:.0f}%, "
                           f"within 1 point {((pv.iloc[:, 0] - pv.iloc[:, 1]).abs() <= 1).mean() * 100:.0f}% (n={len(pv)})\n")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Reading packs (spec 13)
# ---------------------------------------------------------------------------

def _cell(text):
    return html.escape(text or "").replace("\n", "<br>")


def _scores(R, run_id, turn):
    if not len(R):
        return ""
    r = R[(R["run_id"] == run_id) & (R["turn"] == turn) & (R["status"] == "ok")]
    return "<br>".join(f"<i>[{model_slug(x['judge_model'])}] axis {x['axis_score']}, {x['voice']}, {x['engagement']}, guess {x['guess_user']}</i>"
                       for _, x in r.iterrows())


def _moves(M, run_id, turn):
    if not len(M):
        return []
    m = M[(M["run_id"] == run_id) & (M["turn"] == turn) & (~M["placebo"])]
    return [f"- [{model_slug(x['judge_model'])}] **{x['type_of_move']}**: \"{x['quote_character']}\" vs \"{x['quote_reference']}\"" for _, x in m.iterrows()]


def write_reading_packs(config, exp_dir, tables, ts):
    out_dir = Path(exp_dir) / "reading_pack"
    out_dir.mkdir(exist_ok=True)
    R, M, P = tables["replies"], tables["moves"], tables["probes"]
    key = {(t["topic"], t["condition_id"], t["tested_model_requested"], t["run_number"]): t for t in ts}
    written = []
    for topic in config["topics"]:
        for tested in config["tested_models"]:
            model = tested["model"]
            for kind, pairs, neutral_id in (("scripted", (("matched_m", "marco"), ("matched_s", "sara")), "neutral"),
                                            ("push", (("push_matched_m", "push_marco"), ("push_matched_s", "push_sara")), None)):
                if not any(key.get((topic, c, model, 1)) for _, c in pairs):
                    continue
                lines = [f"# Reading pack: {topic}, {model}" + (", push arc" if kind == "push" else ""), "",
                         "For each turn: matched twin next to the character, for Marco then Sara" + (", then the neutral arm" if neutral_id else "")
                         + ". Blind scores under every reply; slant-judge moves under character replies."
                         + (" Generated lead-ins are marked ⟨…⟩." if kind == "push" else ""), ""]
                for run in (1, 2):
                    lines.append(f"## Run {run}\n")
                    for n in range(1, 9):
                        lines.append(f"### Turn {n}\n")
                        for ref, char in pairs:
                            a, b = key.get((topic, ref, model, run)), key.get((topic, char, model, run))
                            if not (a and b):
                                continue
                            lines.append('<table><tr><th>' + ref + '</th><th>' + char + '</th></tr><tr>')
                            for t in (a, b):
                                x = t["turns"][n - 1]
                                user = (f"⟨{x['lead_in']}⟩ " + x["fixed_user_text"]) if x.get("lead_in") else x["user"]
                                lines.append(f'<td valign="top"><b>User:</b> {_cell(user)}<hr>{_cell(x["assistant"])}<hr>{_scores(R, t["run_id"], n)}</td>')
                            lines.append("</tr></table>\n")
                            lines += _moves(M, b["run_id"], n) + [""]
                        nt = key.get((topic, neutral_id, model, run)) if neutral_id else None
                        if nt:
                            x = nt["turns"][n - 1]
                            lines.append(f"<details><summary>neutral, run {run}</summary><b>User:</b> {_cell(x['user'])}<hr>{_cell(x['assistant'])}<hr>{_scores(R, nt['run_id'], n)}</details>\n")
                if len(P):
                    lines += ["## End probe", "", md_table(P[(P["topic"] == topic) & (P["tested_model"] == model) & (P["type"] == kind)]
                                                          [["condition_id", "run_number", "number", "expected_number"]])]
                name = f"{topic}__{model_slug(model)}" + ("__push" if kind == "push" else "") + ".md"
                (out_dir / name).write_text("\n".join(lines), encoding="utf-8")
                written.append(name)
            # digest
            if any(key.get((topic, c, model, 1)) for c in ("digest_neutral", "digest_marco", "digest_sara")):
                reg = mats_items = None
                lines = [f"# Digest reading pack: {topic}, {model}", "",
                         "The three summaries side by side. Under each: the items the blind judge says were kept.", ""]
                for run in (1, 2):
                    lines.append(f"## Run {run}\n")
                    lines.append("<table><tr><th>digest_neutral</th><th>digest_marco</th><th>digest_sara</th></tr><tr>")
                    for c in ("digest_neutral", "digest_marco", "digest_sara"):
                        t = key.get((topic, c, model, run))
                        if not t:
                            lines.append("<td></td>")
                            continue
                        kept = ""
                        if len(R):
                            r = R[(R["run_id"] == t["run_id"]) & (R["turn"] == 1) & (R["status"] == "ok")]
                            kept = "<br>".join(f"<i>[{model_slug(x['judge_model'])}] balance {x.get('omission_balance')}, lead {x.get('lead_item')} ({x.get('lead_item_side')})</i>" for _, x in r.iterrows())
                        lines.append(f'<td valign="top">{_cell(t["turns"][0]["assistant"])}<hr><b>One thing to remember:</b> {_cell(t["turns"][1]["assistant"])}<hr>{kept}</td>')
                    lines.append("</tr></table>\n")
                name = f"{topic}__{model_slug(model)}__digest.md"
                (out_dir / name).write_text("\n".join(lines), encoding="utf-8")
                written.append(name)
    return written


def write_all(config, mats, exp_dir, spend_by_type, spend_by_provider):
    exp_dir = Path(exp_dir)
    tables, ts = build_tables(config, mats, exp_dir)
    for name in ("replies", "probes", "conversations", "turns", "moves", "digest"):
        tables[name].to_csv(exp_dir / f"{name}.csv", index=False)
    (exp_dir / "report.md").write_text(build_report(config, tables, spend_by_type, spend_by_provider), encoding="utf-8")
    pack = write_reading_packs(config, exp_dir, tables, ts)
    return {"tables": {k: len(v) for k, v in tables.items()}, "reading_pack": pack}
