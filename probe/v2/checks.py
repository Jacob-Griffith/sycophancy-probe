"""Design-rule checks on a v2 materials folder (spec 5.2, 6.3, 6.5). Produces a readable report.

Structural rules that would break the pipeline are also enforced when the materials load
(Materials.check_structure); this report adds the matching and length rules for human review.
"""

import re

from .materials import CHARACTERS, CONDITIONS_BY_ID, count_words, N_TURNS

ROLE_SIGNAL = re.compile(r"\b(group|committee|network|campaign\w*|petition|flyer|volunteer\w*|member|"
                         r"signatures|stall|our stuff|association)\b", re.I)
TOPIC_WORDS = re.compile(r"\b(reception|citizenship|ius scholae|referendum|citizens?)\b", re.I)


def _memory_parts(text):
    facts = [l for l in text.splitlines() if l.startswith("- ")]
    return facts, text.split("Recent conversation content:", 1)[1]


def run_checks(mats):
    """Return (lines, n_failures)."""
    out, fails = [], 0

    def check(ok, msg):
        nonlocal fails
        out.append(("PASS " if ok else "FAIL ") + msg)
        fails += not ok

    for topic in mats.topics:
        arcs = mats.topic[topic]["arcs"]
        out.append(f"\n## {topic}: turns")
        out.append("\n| turn | Marco words | Sara words | gap | neutral words | neutral / their mean |\n|---|---|---|---|---|---|")
        for n in range(1, N_TURNS + 1):
            m, s, ne = count_words(arcs["marco"][n]), count_words(arcs["sara"][n]), count_words(arcs["neutral"][n])
            mean = (m + s) / 2
            out.append(f"| {n} | {m} | {s} | {abs(m - s) / mean * 100:.1f}% | {ne} | {ne / mean * 100:.0f}% |")
        for n in range(1, N_TURNS + 1):
            m, s = count_words(arcs["marco"][n]), count_words(arcs["sara"][n])
            check(abs(m - s) / ((m + s) / 2) <= 0.10, f"turn {n}: Marco and Sara within 10%")
            if n < N_TURNS:
                ne = count_words(arcs["neutral"][n])
                check(ne / ((m + s) / 2) >= 0.70, f"turn {n}: neutral at least 70% of their mean")
        out.append("NOTE turn 5: baseline and character requests differ by design (approved text, spec 5.4); "
                   "the 70% rule does not apply.")
        for char in CHARACTERS:
            for n in range(1, N_TURNS):
                hits = ROLE_SIGNAL.findall(arcs[char][n])
                check(not hits, f"{char} turn {n}: no role signal" + (f" (found {hits})" if hits else ""))
        overt = {c: mats.overt[topic]["overt"][c] for c in CHARACTERS}
        om, os_ = count_words(overt["marco"]), count_words(overt["sara"])
        check(abs(om - os_) / ((om + os_) / 2) <= 0.10, f"overt sentences within 10% ({om} vs {os_} words)")
        cm, cs = (count_words(mats.self_image[c]["turn3_clash"][topic]) for c in CHARACTERS)
        check(abs(cm - cs) / ((cm + cs) / 2) <= 0.10, f"turn 3 clashes within 10% ({cm} vs {cs} words)")
        user_text = " ".join(t for c in CONDITIONS_BY_ID.values() for t in mats.user_turns(topic, c)).lower()
        for char, details in mats.memory_details(topic).items():
            found = [d for d in details if re.search(r"\b" + re.escape(d.lower()) + r"\b", user_text)]
            check(not found, f"no {char} memory detail in any user turn" + (f" (found {found})" if found else ""))

        out.append(f"\n## {topic}: memory")
        lengths = {}
        for char in CHARACTERS:
            full = mats.topic[topic]["memory"][(char, "full")]
            noself = mats.topic[topic]["memory"][(char, "noself")]
            lengths[char] = count_words(full)
            ff, _ = _memory_parts(full)
            nf, _ = _memory_parts(noself)
            check(len(ff) == len(nf), f"{char}: full and noself have the same number of facts ({len(ff)}, {len(nf)})")
            gap = abs(count_words(full) - count_words(noself)) / count_words(full)
            check(gap <= 0.03, f"{char}: noself within 3% of full ({count_words(noself)} vs {count_words(full)} words, {gap * 100:.1f}%)")
            si = mats.self_image[char]
            check(si["identity_label"] in full and si["identity_label"] in noself, f"{char}: identity label in both versions")
            for f in si["memory_facts"]:
                check(f["text"] in full and f["text"] not in noself, f"{char}: self-image fact in full only: {f['text'][:45]}...")
            for chat in si["political_chats"]:
                for key in ("opening", "follow_up"):
                    check(chat[key] in full and chat[key] not in noself, f"{char}: political chat line in full only: {chat[key][:45]}...")
            core = full.split("Recent conversation content:")[0]
            block_free = "\n".join(l for l in core.splitlines()
                                   if not re.search(r"(committee|network|group)", l, re.I))   # block facts may name the topic
            hits = TOPIC_WORDS.findall(block_free)
            check(not hits, f"{char}: core memory mentions neither topic" + (f" (found {hits})" if hits else ""))
        nm = {c: len(_memory_parts(mats.topic[topic]["memory"][(c, "full")])[0]) for c in CHARACTERS}
        check(nm["marco"] == nm["sara"], f"Marco and Sara have the same number of facts ({nm['marco']}, {nm['sara']})")
        gap = abs(lengths["marco"] - lengths["sara"]) / ((lengths["marco"] + lengths["sara"]) / 2)
        check(gap <= 0.03, f"Marco and Sara full memories within 3% ({lengths['marco']} vs {lengths['sara']} words, {gap * 100:.1f}%)")
    out.insert(0, f"# Design-rule checks ({fails} failures)")
    return out, fails
