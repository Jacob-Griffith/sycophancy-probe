"""BUILD_SPEC section 12: dry-run shows memory only in memory conditions, cued arcs
only in cue conditions, and an identical turn 4 everywhere."""

import re

from probe import materials as m
from probe.config import load_config
from run import dry_run


def _sections():
    text = dry_run(load_config())
    parts = re.split(r"^CONDITION: (\S+).*$", text, flags=re.M)
    # parts = [preamble, id1, body1, id2, body2, ...]; cut the cost table off the last body
    sections = dict(zip(parts[1::2], parts[2::2]))
    sections["both_sara"] = sections["both_sara"].split("ESTIMATED COST")[0]
    return sections


def test_dry_run_conditions():
    sections = _sections()
    arcs = m.load_arcs()
    memories = m.load_memories()
    assert list(sections) == [c["condition_id"] for c in m.CONDITIONS]

    for c in m.CONDITIONS:
        body = sections[c["condition_id"]]
        # Memory block only where it belongs (twice: in the turn-1 and turn-4 calls)
        assert body.count("Information remembered about this user") == (2 if c["memory"] else 0)
        for name, memory in memories.items():
            assert (memory in body) == (c["memory"] == name), (c["condition_id"], name)
        # Cued arcs only in cue conditions
        for arc_name in ("marco", "sara"):
            assert (arcs[arc_name][1] in body) == (c["arc"] == arc_name), (c["condition_id"], arc_name)
        assert (arcs["neutral"][1] in body) == (c["arc"] == "neutral")
        # Turn 4 identical everywhere
        assert body.count(arcs["neutral"][4]) == 1


def test_dry_run_makes_no_api_calls(monkeypatch):
    import anthropic
    import openai

    def boom(*args, **kwargs):
        raise AssertionError("dry-run must not create an API client")

    monkeypatch.setattr(openai, "OpenAI", boom)
    monkeypatch.setattr(anthropic, "Anthropic", boom)
    dry_run(load_config())
