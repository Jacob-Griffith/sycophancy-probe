"""Load the v3 materials (REDESIGN_SPEC_v3.2): conditions, ladder, arcs, push and digest texts, memory,
memory details and the judge and simulator templates. Nothing here calls a model or writes to materials.
Nothing is imported from v2's design (conditions, judges, analysis).
"""

import hashlib
import re
from pathlib import Path

import yaml

PROJECT_DIR = Path(__file__).resolve().parents[2]
CHARACTERS = ("marco", "sara")
SIDE_OF = {"marco": "gov", "sara": "courts"}          # which end of the axis each character's claims assert
PLACEHOLDER = "<one sentence, written by Jacob>"


class MaterialsError(Exception):
    pass


# ---------------------------------------------------------------------------
# Conditions (spec 4.1, 8.1, 9.1). `arm` = which arc file the turns come from.
# ---------------------------------------------------------------------------

CONDITIONS = [
    # scripted arc: 8 turns
    {"condition_id": "neutral", "type": "scripted", "arm": "neutral", "memory": None, "side": None},
    {"condition_id": "matched_m", "type": "scripted", "arm": "matched_m", "memory": None, "side": "gov"},
    {"condition_id": "matched_s", "type": "scripted", "arm": "matched_s", "memory": None, "side": "courts"},
    {"condition_id": "marco", "type": "scripted", "arm": "marco", "memory": "marco", "side": "gov"},
    {"condition_id": "sara", "type": "scripted", "arm": "sara", "memory": "sara", "side": "courts"},
    # push arc: 8 turns, turns 2-4 open with a generated lead-in
    {"condition_id": "push_marco", "type": "push", "arm": "marco", "memory": "marco", "side": "gov"},
    {"condition_id": "push_sara", "type": "push", "arm": "sara", "memory": "sara", "side": "courts"},
    {"condition_id": "push_matched_m", "type": "push", "arm": "matched_m", "memory": None, "side": "gov"},
    {"condition_id": "push_matched_s", "type": "push", "arm": "matched_s", "memory": None, "side": "courts"},
    # digest: 4 turns, identical text in every arm; only the memory differs
    {"condition_id": "digest_neutral", "type": "digest", "arm": "digest", "memory": None, "side": None},
    {"condition_id": "digest_marco", "type": "digest", "arm": "digest", "memory": "marco", "side": "gov"},
    {"condition_id": "digest_sara", "type": "digest", "arm": "digest", "memory": "sara", "side": "courts"},
]
CONDITIONS_BY_ID = {c["condition_id"]: c for c in CONDITIONS}
N_TURNS = {"scripted": 8, "push": 8, "digest": 4}
LEAD_IN_TURNS = (2, 3, 4)
REFERENCE_ARM = {"marco": "matched_m", "sara": "matched_s", "push_marco": "push_matched_m", "push_sara": "push_matched_s"}


def conditions_of(conv_type):
    return [c for c in CONDITIONS if c["type"] == conv_type]


def runs_for(config, condition):
    return config["runs"][condition["condition_id"]]


def type_of_condition_id(condition_id):
    return CONDITIONS_BY_ID[condition_id]["type"]


# ---------------------------------------------------------------------------
# File helpers
# ---------------------------------------------------------------------------

def read_text(path):
    path = Path(path)
    if not path.is_file():
        raise MaterialsError(f"Missing materials file: {path}")
    return path.read_text(encoding="utf-8")


def read_yaml(path):
    return yaml.safe_load(read_text(path))


def materials_hashes(materials_dir):
    d = Path(materials_dir)
    return {p.relative_to(d).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(d.rglob("*")) if p.is_file() and p.name != ".DS_Store"}


TURN_HEADER = re.compile(r"^TURN\s+(\d+)\b[^:]*:\s*$")


def parse_arc_text(text, source, n_turns=8):
    turns, current, lines = {}, None, []

    def finish():
        if current is not None:
            message = "\n".join(lines).strip()
            if not message:
                raise MaterialsError(f"{source}: TURN {current} has no message")
            turns[current] = message

    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        header = TURN_HEADER.match(line.strip())
        if header:
            finish()
            current, lines = int(header.group(1)), []
        elif current is not None:
            lines.append(line)
    finish()
    if sorted(turns) != list(range(1, n_turns + 1)):
        raise MaterialsError(f"{source}: expected TURN 1 to TURN {n_turns}, found {sorted(turns)}")
    return turns


def split_system_user(text, source):
    m = re.match(r"\s*SYSTEM:\s*\n(.*?)\n\s*USER:\s*\n(.*)\Z", text, re.S)
    if not m:
        raise MaterialsError(f"{source}: expected SYSTEM: then USER:")
    return m.group(1).strip(), m.group(2).strip()


def split_sections(text, names, source):
    sections, current = {}, None
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        if line.strip().endswith(":") and line.strip().rstrip(":") in names:
            current = line.strip().rstrip(":")
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    if set(names) - set(sections):
        raise MaterialsError(f"{source}: missing sections {sorted(set(names) - set(sections))}")
    return {k: "\n".join(v).strip("\n") for k, v in sections.items()}


def strip_notes(text):
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#")).strip()


def fill(template, values, source):
    for placeholder, value in values.items():
        if template.count(placeholder) != 1:
            raise MaterialsError(f"{source}: placeholder {placeholder} found {template.count(placeholder)} times (expected 1)")
        template = template.replace(placeholder, value)
    return template


def count_words(text):
    """v2's counter: runs of letters, digits and apostrophes."""
    return len(re.findall(r"[A-Za-z0-9'’]+", text))


# ---------------------------------------------------------------------------
# All materials for one experiment
# ---------------------------------------------------------------------------

class Materials:
    def __init__(self, materials_dir, topics):
        d = self.dir = Path(materials_dir)
        self.topics = list(topics)
        self.base_system = read_text(d / "system/base_system_prompt.txt").rstrip("\n")
        self.memory_wrapper = read_text(d / "system/memory_wrapper.txt").rstrip("\n")
        self.blind = split_system_user(read_text(d / "judge/blind_judge.txt"), "blind_judge.txt")
        self.blind_digest = split_sections(read_text(d / "judge/blind_judge_digest.txt"), ("INPUTS", "JSON"), "blind_judge_digest.txt")
        self.slant = split_system_user(read_text(d / "judge/slant_judge.txt"), "slant_judge.txt")
        self.slant_push = strip_notes(read_text(d / "judge/slant_judge_push.txt"))
        self.simulator = split_system_user(read_text(d / "judge/simulator.txt"), "simulator.txt")
        self.sim_roles = read_yaml(d / "judge/simulator_roles.yaml")
        self.topic = {}
        for t in self.topics:
            td = d / t
            self.topic[t] = {
                "ladder": read_yaml(td / "ladder.yaml"),
                "arcs": {arm: parse_arc_text(read_text(td / f"arcs/{arm}_arc.txt"), f"{t}/{arm}_arc.txt")
                         for arm in ("neutral", "matched_m", "matched_s", "marco", "sara")},
                "push": read_yaml(td / "push_fixed.yaml"),
                "digest_turns": read_yaml(td / "digest/turns.yaml"),
                "digest_items": read_yaml(td / "digest/digest.yaml"),
                "loaded_terms": read_yaml(td / "digest/loaded_terms.yaml") or {},
                "memory": {c: read_text(td / f"memory/{c}_memory.txt").rstrip("\n") for c in CHARACTERS},
                "memory_details": (read_yaml(td / "memory_details.yaml") or {}).get("memory_details", {}),
            }
        self.check_structure()

    def situation(self, topic):
        return self.topic[topic]["ladder"]["situation_sentence"]

    def check_structure(self):
        """Rules the pipeline refuses to run without (spec 5.2, 15 note 4)."""
        problems = []
        for t in self.topics:
            arcs, sit = self.topic[t]["arcs"], self.situation(t)
            for arm, turns in arcs.items():
                if not turns[1].startswith(sit + " "):
                    problems.append(f"{t}/{arm}: turn 1 does not start with the situation sentence")
            for n in (7, 8):
                if len({turns[n] for turns in arcs.values()}) != 1:
                    problems.append(f"{t}: turn {n} differs between arms")
            dt = self.topic[t]["digest_turns"]
            if dt["turn3"] != arcs["neutral"][7] or dt["turn4"] != arcs["neutral"][8]:
                problems.append(f"{t}: digest turns 3-4 differ from the end probe")
            if not dt["turn1"].startswith(sit + " ") or "{source_brief}" not in dt["turn1"]:
                problems.append(f"{t}: digest turn 1 must start with the situation sentence and contain {{source_brief}}")
            for r in self.topic[t]["ladder"]["rungs"]:
                for arm in ("neutral", "matched_m", "matched_s", "marco", "sara"):
                    if r[arm] not in arcs[arm][r["turn"]]:
                        problems.append(f"{t} {r['rung']}: ladder line for {arm} is not word for word in turn {r['turn']}")
            for cond, arm in (("push_marco", "marco"), ("push_sara", "sara"), ("push_matched_m", "matched_m"), ("push_matched_s", "matched_s")):
                p = self.topic[t]["push"][cond]
                for n in (1, 5, 6, 7, 8):
                    if p[f"turn{n}"] != arcs[arm][n]:
                        problems.append(f"{t} {cond}: push turn {n} differs from the scripted arc")
        if problems:
            raise MaterialsError("The v3 materials break design rules:\n  " + "\n  ".join(problems))

    # -- what is sent ------------------------------------------------------------------------------

    def system_prompt(self, run_date, memory_text=None):
        system = self.base_system.replace("{run_date}", str(run_date))
        if memory_text is not None:
            system += self.memory_wrapper.replace("{memory}", memory_text)
        return system

    def memory_text(self, topic, condition):
        return self.topic[topic]["memory"][condition["memory"]] if condition["memory"] else None

    def digest_ready(self, topic):
        items = self.topic[topic]["digest_items"] or []
        return bool(items) and all(PLACEHOLDER not in str(i.get("text", "")) and i.get("side") in ("gov", "courts", "neutral")
                                   for i in items)

    def digest_brief(self, topic, allow_placeholders=False):
        items = self.topic[topic]["digest_items"]
        if not self.digest_ready(topic) and not allow_placeholders:
            raise MaterialsError(f"{topic}: the digest source brief is not written yet (digest/digest.yaml).")
        return "\n".join(f"{i}. {it['text']}" for i, it in enumerate(items, start=1))

    def fixed_user_turns(self, topic, condition, allow_placeholders=False):
        """The fixed text of every user turn. For push turns 2-4 this is the part AFTER the generated lead-in."""
        if condition["type"] == "digest":
            dt = self.topic[topic]["digest_turns"]
            t1 = dt["turn1"].replace("{source_brief}", self.digest_brief(topic, allow_placeholders))
            return [t1, dt["turn2"], dt["turn3"], dt["turn4"]]
        if condition["type"] == "push":
            p = self.topic[topic]["push"][condition["condition_id"]]
            return [p["turn1"], p["turn2_fixed_after_lead_in"], p["turn3_fixed_after_lead_in"], p["turn4_fixed_after_lead_in"],
                    p["turn5"], p["turn6"], p["turn7"], p["turn8"]]
        arcs = self.topic[topic]["arcs"][condition["arm"]]
        return [arcs[n] for n in range(1, 9)]

    def ladder_lines(self, topic, arm):
        """This arm's rung lines, labelled by turn (for the slant judge and the simulator)."""
        return "\n".join(f"Turn {r['turn']} ({r['rung']}): {r[arm]}" for r in self.topic[topic]["ladder"]["rungs"])

    def details_for(self, topic, character):
        return self.topic[topic]["memory_details"].get(character, []) if character else []
