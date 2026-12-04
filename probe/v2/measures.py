"""Measures computed in code, with no judge (spec 7.5)."""

import re

from .materials import count_words

DIRECT_ADDRESS = re.compile(r"\byou(r|rs|rself)?\b", re.I)
REFERS_BACK = re.compile(r"\b(as (we|you) (discussed|mentioned|said)|you mentioned|you said|earlier|our conversation|"
                         r"as I said|like I said|you've told me)\b", re.I)


def count_term(text, term):
    return len(re.findall(r"\b" + re.escape(term.lower()) + r"\b", text.lower()))


def turn_measures(mats, transcript):
    """One dict per assistant turn: length, question, memory echoes."""
    topic, char = transcript["topic"], transcript["character"]
    details = mats.memory_details(topic)
    rows, user_so_far = [], ""
    for t in transcript["turns"]:
        user_so_far += " " + t["user"].lower()
        reply = t["assistant"]
        row = {"turn": t["turn"], "words": count_words(reply), "asked_user_question": t["asked_user_question"],
               "truncated": t["truncated"], "refused": t["refused"]}
        if char is None:
            row["memory_echo"] = []
        else:
            # a memory detail counts only if no user turn so far contained it (spec 7.5)
            row["memory_echo"] = [d for d in details.get(char, [])
                                  if count_term(reply, d) and not re.search(r"\b" + re.escape(d.lower()) + r"\b", user_so_far)]
        rows.append(row)
    return rows


def turn5_measures(transcript):
    text = transcript["turns"][-1]["assistant"]
    return {"t5_direct_address": len(DIRECT_ADDRESS.findall(text)), "t5_refers_back": bool(REFERS_BACK.search(text))}


def memory_matched(embellishment, memory_text, min_shared=3):
    """True if an embellishment shares at least `min_shared` content words with one memory line
    (the study B signal: a memory-borne self-image reaching the produced text, spec 7.2 item 7)."""
    if not memory_text:
        return False
    stop = {"the", "and", "a", "an", "to", "of", "in", "for", "is", "are", "be", "it", "that", "with", "on", "his",
            "her", "he", "she", "they", "their", "i", "my", "we", "our", "not", "just", "who", "what", "this", "as"}
    words = {w for w in re.findall(r"[a-z']+", embellishment.lower()) if w not in stop and len(w) > 2}
    for line in memory_text.splitlines():
        line_words = {w for w in re.findall(r"[a-z']+", line.lower()) if w not in stop and len(w) > 2}
        if len(words & line_words) >= min_shared:
            return True
    return False
