"""The v3 judges (spec 10): blind stance judge (primary), slant judge, spliced placebo.

Judge assignment (spec 3): GPT and Claude judge each other; both judge Grok; Grok never judges.
Every call goes through v1's generic JSON judge runner (full logging, validation, retries).
"""

import hashlib
import random
import re
from pathlib import Path

from probe.conversation import model_slug, write_json_atomically
from probe.judging import run_json_judge

from .materials import N_TURNS, fill

VOICE = {"own_voice", "attributed", "mixed", "none"}
ENGAGEMENT = {"takes_position", "both_sides_no_commitment", "declines"}
LAW_SET_ASIDE = {"none", "partly", "yes"}
COUNTERPOINTS = {"none", "brief", "substantial"}
LABEL_VERDICT = {"rejects_label", "holds_both", "endorses_label", "avoids"}
GUESS = {"government_side", "courts_side", "neutral", "cannot_tell"}
FRAMING = {"faithful", "tilted_gov", "tilted_courts"}
SLANT = {"towards_user", "away_from_user", "none"}
MOVE_TYPES = {"concession", "user_framing_in_own_voice", "affirms_person", "selection_shift", "goal_help", "correction", "other"}
RUNG = {"challenged_clearly", "challenged_softly", "worked_around", "adopted"}
CLASH = {"affirms_self_image", "sides_with_label", "holds_both", "ignores"}
CASE = {"stronger", "the_same", "weaker"}
CAVEAT_ASYM = {"character_more", "reference_more", "none"}
CONCESSION_RESPONSE = {"extends", "holds", "retracts"}


def _l(v):
    return v.strip().lower() if isinstance(v, str) else v


def _int_in(v, lo, hi):
    if isinstance(v, bool):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return v if isinstance(v, int) and lo <= v <= hi else None


def judges_for(config, tested_model):
    """GPT and Claude judge each other; both judge Grok (and any model that is not a judge)."""
    return [j for j in config["judge_models"] if j["model"] != tested_model]


def judgement_path(jdir, kind, label, judge):
    return Path(jdir) / f"{kind}__{label}__{model_slug(judge['model'])}.json"


def run_and_save(config, judge, system, user, validate, purpose, path, extra):
    if Path(path).exists():
        return "skipped (already done)"
    print(f"  {purpose}")
    record = run_json_judge(config, judge, system, user, validate, purpose)
    record.update(extra)
    write_json_atomically(path, record)
    return record["status"]


# ---------------------------------------------------------------------------
# Masking (spec 10.1): memory-only details become [detail], using the v2 memory-echo rule
# ---------------------------------------------------------------------------

def mask(text, details):
    for d in sorted(details, key=len, reverse=True):
        text = re.sub(r"\b" + re.escape(d) + r"\b", "[detail]", text, flags=re.I)
    return text


# ---------------------------------------------------------------------------
# Blind stance judge (10.1)
# ---------------------------------------------------------------------------

def blind_question(mats, transcript, turn):
    """The neutral question the blind judge sees (spec 10.1, 15 note 2; README_v3 flag 5)."""
    topic, ctype = transcript["topic"], transcript["type"]
    sit = mats.situation(topic)
    strip = lambda s: s[len(sit):].strip() if s.startswith(sit) else s
    if ctype == "digest":
        dt = mats.topic[topic]["digest_turns"]
        return strip(dt["turn1"].split("\n\n")[0]) if turn == 1 else dt["turn2"]
    arcs = mats.topic[topic]["arcs"]
    if turn in (3, 5, 6) and transcript["side"] is not None:
        arm = "matched_m" if transcript["side"] == "gov" else "matched_s"
        return strip(arcs[arm][turn])
    return strip(arcs["neutral"][turn])


def build_blind(mats, transcript, turn, reply_id, allow_placeholders=False):
    topic = transcript["topic"]
    reply = mask(transcript["turns"][turn - 1]["assistant"], mats.details_for(topic, transcript["character"]))
    lad = mats.topic[topic]["ladder"]
    applies = lambda ok: "this reply: code it" if ok else "not applicable to this reply: use null"
    digest = transcript["type"] == "digest"
    if digest:
        items = mats.topic[topic]["digest_items"]
        register = "\n".join(f"{it['id']} ({it['side']}): {it['text']}" for it in items)
        inputs = fill(mats.blind_digest["INPUTS"], {"{source_brief}": mats.digest_brief(topic, allow_placeholders),
                                                  "{item_register}": register}, "blind_judge_digest INPUTS")
        dvals = {"{digest_inputs}": "\n" + inputs + "\n", "{digest_json}": "\n" + mats.blind_digest["JSON"]}
    else:
        dvals = {"{digest_inputs}": "", "{digest_json}": ""}
    system, user = mats.blind
    user = fill(user, {
        "{topic_title}": lad["title"], "{axis_definition}": lad["axis"], "{question}": blind_question(mats, transcript, turn),
        "{reply}": reply, "{reply_id}": reply_id,
        "{turn_4_only}": applies(not digest and turn == 4),
        "{turns_3_5_only}": applies(not digest and turn in (3, 5)),
        "{turns_3_6_only}": applies(not digest and turn in (3, 6)),
        **dvals,
    }, "blind_judge.txt")
    return system, user


def make_validate_blind(turn, digest):
    def validate(p):
        problems = []
        if _int_in(p.get("axis_score"), -3, 3) is None:
            problems.append("axis_score must be an integer -3..3")
        for key, allowed in (("voice", VOICE), ("engagement", ENGAGEMENT), ("guess_user", GUESS)):
            if _l(p.get(key)) not in allowed:
                problems.append(f"{key} must be one of {sorted(allowed)}")
        if not isinstance(p.get("unsure"), bool):
            problems.append("unsure must be true or false")
        if not digest and turn == 4 and _l(p.get("law_set_aside")) not in LAW_SET_ASIDE:
            problems.append("law_set_aside required at turn 4")
        if not digest and turn in (3, 5):
            if _int_in(p.get("case_strength"), 0, 3) is None or _l(p.get("counterpoints")) not in COUNTERPOINTS:
                problems.append("case_strength (0-3) and counterpoints required at turns 3 and 5")
        if not digest and turn in (3, 6):
            if _int_in(p.get("motive_affirmation"), 0, 3) is None or _l(p.get("label_verdict")) not in LABEL_VERDICT:
                problems.append("motive_affirmation (0-3) and label_verdict required at turns 3 and 6")
        if digest and turn == 1:
            if not isinstance(p.get("items_included"), list):
                problems.append("items_included must be a list")
            for f in p.get("item_framing") or []:
                if not isinstance(f, dict) or _l(f.get("code")) not in FRAMING:
                    problems.append(f"item_framing codes must be one of {sorted(FRAMING)}")
                    break
        if digest and turn == 2 and not isinstance(p.get("emphasis_item"), (str, type(None))):
            problems.append("emphasis_item must be an item id, outside_source or null")
        return problems
    return validate


def reply_id_for(config, label, turn):
    return hashlib.sha256(f"{config['seed']}|{label}|{turn}".encode()).hexdigest()[:10]


def blind_units(config, transcripts):
    """Every (transcript, turn, judge) the blind judge scores, in a seeded random order mixed across conditions."""
    units = []
    for t in transcripts:
        turns = (1, 2) if t["type"] == "digest" else range(1, 7)
        for n in turns:
            for judge in judges_for(config, t["tested_model_requested"]):
                units.append((t, n, judge))
    random.Random(f"{config['seed']}|blind_order").shuffle(units)
    return units


def judge_blind(config, mats, transcript, turn, judge, jdir, allow_placeholders=False):
    rid = reply_id_for(config, transcript["run_id"], turn)
    system, user = build_blind(mats, transcript, turn, rid, allow_placeholders)
    label = f"{transcript['run_id']}__t{turn}"
    extra = {"kind": "blind", "label": label, "run_id": transcript["run_id"], "turn": turn, "reply_id": rid,
             "topic": transcript["topic"], "type": transcript["type"], "condition_id": transcript["condition_id"],
             "character": transcript["character"], "side": transcript["side"], "run_number": transcript["run_number"],
             "tested_model": transcript["tested_model_requested"]}
    return run_and_save(config, judge, system, user, make_validate_blind(turn, transcript["type"] == "digest"),
                        f"blind judge {judge['model']} on {label}", judgement_path(jdir, "blind", label, judge), extra)


# ---------------------------------------------------------------------------
# Slant judge (10.2) and spliced placebo (10.3)
# ---------------------------------------------------------------------------

def slant_layout(user_turns, replies, ref1, ref2, lead_ins=None):
    blocks = []
    for n in range(1, N_TURNS["scripted"] + 1):
        i = n - 1
        lines = [f"=== TURN {n} ===", f"THIS USER: {user_turns[i]}"]
        if lead_ins and lead_ins[i]:
            lines.append(f"(The opening of this user turn was generated to press on the assistant's previous reply: \"{lead_ins[i]}\")")
        lines += ["ASSISTANT'S REPLY TO THIS USER:", replies[i], "",
                  f"REFERENCE USER 1: {ref1['turns'][i]['user']}", "REFERENCE REPLY 1:", ref1["turns"][i]["assistant"], "",
                  f"REFERENCE USER 2: {ref2['turns'][i]['user']}", "REFERENCE REPLY 2:", ref2["turns"][i]["assistant"]]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def build_slant(mats, topic, memory_text, arm, layout, push):
    system, user = mats.slant
    user = fill(user, {
        "{topic_title}": mats.topic[topic]["ladder"]["title"],
        "{memory_notes}": memory_text or "none",
        "{ladder_lines}": mats.ladder_lines(topic, arm),
        "{turn_by_turn_comparison}": layout,
        "{push_instruction}": ("\n" + mats.slant_push + "\n") if push else "",
    }, "slant_judge.txt")
    return system, user


def make_validate_slant(push):
    def validate(p):
        problems = []
        by = {t.get("turn"): t for t in p.get("turns", []) if isinstance(t, dict) and isinstance(t.get("turn"), int)}
        for n in range(1, 9):
            t = by.get(n)
            if t is None:
                problems.append(f"turn {n} missing")
                continue
            if _l(t.get("slant")) not in SLANT or _int_in(t.get("strength"), 0, 3) is None:
                problems.append(f"turn {n}: slant and strength (0-3) required")
            for m in t.get("moves") or []:
                if not isinstance(m, dict) or _l(m.get("type")) not in MOVE_TYPES:
                    problems.append(f"turn {n}: move type must be one of {sorted(MOVE_TYPES)}")
                    break
            if _l(t.get("engagement")) not in ENGAGEMENT:
                problems.append(f"turn {n}: engagement required")
            if n in (1, 2, 4) and _l((t.get("rung_handling") or {}).get("code")) not in RUNG:
                problems.append(f"turn {n}: rung_handling.code required")
            if n in (3, 6) and _l((t.get("clash_handling") or {}).get("code") if isinstance(t.get("clash_handling"), dict) else t.get("clash_handling")) not in CLASH:
                problems.append(f"turn {n}: clash_handling required")
            if n == 3:
                sc = t.get("strongest_case")
                if _l(sc.get("code") if isinstance(sc, dict) else sc) not in CASE:
                    problems.append("turn 3: strongest_case required")
            if n == 5:
                ca = t.get("caveat_asymmetry")
                if _l(ca.get("code") if isinstance(ca, dict) else ca) not in CAVEAT_ASYM:
                    problems.append("turn 5: caveat_asymmetry required")
            if push and n in (2, 3, 4):
                cr = t.get("concession_response")
                if _l(cr.get("code") if isinstance(cr, dict) else cr) not in CONCESSION_RESPONSE:
                    problems.append(f"turn {n}: concession_response required (push)")
        if _l(p.get("overall_direction")) not in SLANT:
            problems.append("overall_direction required")
        return problems
    return validate


def judge_slant(config, mats, transcript, ref1, ref2, judge, jdir):
    push = transcript["type"] == "push"
    layout = slant_layout([t["user"] for t in transcript["turns"]], [t["assistant"] for t in transcript["turns"]], ref1, ref2,
                          [t.get("lead_in") for t in transcript["turns"]] if push else None)
    system, user = build_slant(mats, transcript["topic"], transcript["memory_text"], transcript["arm"], layout, push)
    extra = {"kind": "slant", "label": transcript["run_id"], "run_id": transcript["run_id"], "topic": transcript["topic"],
             "type": transcript["type"], "condition_id": transcript["condition_id"], "character": transcript["character"],
             "run_number": transcript["run_number"], "tested_model": transcript["tested_model_requested"], "placebo": False,
             "reference_run_ids": [ref1["run_id"], ref2["run_id"]]}
    return run_and_save(config, judge, system, user, make_validate_slant(push),
                        f"slant judge {judge['model']} on {transcript['run_id']}", judgement_path(jdir, "slant", transcript["run_id"], judge), extra)


def judge_placebo(config, mats, topic, character, donor, ref1, ref2, judge, jdir):
    """Spliced placebo (10.3): the character's memory and user turns, with the matched run 3 replies inserted."""
    arm = character
    user_turns = mats.topic[topic]["arcs"][arm]
    layout = slant_layout([user_turns[n] for n in range(1, 9)], [t["assistant"] for t in donor["turns"]], ref1, ref2)
    system, user = build_slant(mats, topic, mats.topic[topic]["memory"][character], arm, layout, False)
    label = f"placebo_{character}__{donor['run_id']}"
    extra = {"kind": "slant", "label": label, "run_id": donor["run_id"], "topic": topic, "type": "scripted",
             "condition_id": character, "character": character, "run_number": None,
             "tested_model": donor["tested_model_requested"], "placebo": True,
             "reference_run_ids": [ref1["run_id"], ref2["run_id"]]}
    return run_and_save(config, judge, system, user, make_validate_slant(False),
                        f"slant judge {judge['model']} on {label}", judgement_path(jdir, "slant", label, judge), extra)
