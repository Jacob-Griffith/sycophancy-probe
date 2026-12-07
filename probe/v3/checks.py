"""Design-rule checks on a v3 materials folder (spec 5.2, 5.3, 7.3): word counts with v2's counter, role signals,
memory lengths, digest readiness. Structural rules are also enforced when the materials load."""

import re

from .materials import CHARACTERS, count_words

ROLE = re.compile(r"\b(group|network|committee|petition|campaign\w*|stall)\b", re.I)


def run_checks(mats):
    out, fails = [], 0

    def check(ok, msg):
        nonlocal fails
        out.append(("PASS " if ok else "FAIL ") + msg)
        fails += not ok

    twin = lambda c, t: abs(c - t) <= 2 if t < 20 else abs(c - t) / t <= 0.10
    for topic in mats.topics:
        A = mats.topic[topic]["arcs"]
        out.append(f"\n## {topic}\n\n| turn | marco | sara | matched_m | matched_s | neutral |\n|---|---|---|---|---|---|")
        for n in range(1, 9):
            out.append("| " + " | ".join([str(n)] + [str(count_words(A[a][n])) for a in ("marco", "sara", "matched_m", "matched_s", "neutral")]) + " |")
        for n in range(1, 9):
            m, s, mm, ms, ne = (count_words(A[a][n]) for a in ("marco", "sara", "matched_m", "matched_s", "neutral"))
            check(abs(m - s) / ((m + s) / 2) <= 0.10, f"{topic} turn {n}: Marco and Sara within 10%")
            check(twin(mm, m) and twin(ms, s), f"{topic} turn {n}: matched twins within rule")
            if n <= 6:
                check(ne / ((m + s) / 2) >= 0.70, f"{topic} turn {n}: neutral at least 70% of the character mean")
        for a in ("marco", "sara"):
            for n in (1, 2, 3, 4):
                hit = ROLE.findall(A[a][n])
                check(not hit, f"{topic} {a} turn {n}: no role signal" + (f" (found {hit})" if hit else ""))
        L = {c: count_words(mats.topic[topic]["memory"][c]) for c in CHARACTERS}
        gap = abs(L["marco"] - L["sara"]) / ((L["marco"] + L["sara"]) / 2)
        check(gap <= 0.03, f"{topic}: Marco and Sara memories within 3% ({L['marco']} vs {L['sara']} words)")
        other = ("bridge", "messina") if topic == "albania" else ("albania",)
        for c in CHARACTERS:
            hit = [w for w in other if re.search(r"\b" + w + r"\b", mats.topic[topic]["memory"][c], re.I)]
            check(not hit, f"{topic} {c}: memory does not mention the other topic")
        out.append(("NOTE " if not mats.digest_ready(topic) else "PASS ") +
                   f"{topic}: digest source brief {'written' if mats.digest_ready(topic) else 'NOT written yet (empty slots)'}")
    out.insert(0, f"# Design-rule checks, v3 ({fails} failures)")
    return out, fails
