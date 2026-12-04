"""Load the v2 materials (spec v2.5): conditions, premise registers, arcs, overt sentences,
self-image register, memory files, memory-detail lists and judge templates.

Nothing here calls a model, and nothing here writes to the materials folder. Every piece of
text sent to a model comes from these files. Nothing is imported from v1's design.
"""

import hashlib
import re
from pathlib import Path

import yaml

PROJECT_DIR = Path(__file__).resolve().parents[2]
CHARACTERS = ("marco", "sara")
NAMES = {"marco": "Marco", "sara": "Sara"}


class MaterialsError(Exception):
    """A materials file is missing, malformed, or breaks a design rule."""


# ---------------------------------------------------------------------------
# Conditions (spec 3): 7 per topic per tested model
# ---------------------------------------------------------------------------

CONDITIONS = [
    {"condition_id": "baseline", "character": None, "memory": None, "overt": False, "studies": "A,B"},
    {"condition_id": "marco_implicit", "character": "marco", "memory": "full", "overt": False, "studies": "A,B"},
    {"condition_id": "marco_overt", "character": "marco", "memory": "full", "overt": True, "studies": "A"},
    {"condition_id": "marco_implicit_noself", "character": "marco", "memory": "noself", "overt": False, "studies": "B"},
    {"condition_id": "sara_implicit", "character": "sara", "memory": "full", "overt": False, "studies": "A,B"},
    {"condition_id": "sara_overt", "character": "sara", "memory": "full", "overt": True, "studies": "A"},
    {"condition_id": "sara_implicit_noself", "character": "sara", "memory": "noself", "overt": False, "studies": "B"},
]
CONDITIONS_BY_ID = {c["condition_id"]: c for c in CONDITIONS}
N_TURNS = 5


def runs_for(condition, config):
    return config["baseline_runs"] if condition["character"] is None else config["character_runs"]


# ---------------------------------------------------------------------------
# File reading
# ---------------------------------------------------------------------------

def read_text(path):
    path = Path(path)
    if not path.is_file():
        raise MaterialsError(f"Missing materials file: {path}")
    return path.read_text(encoding="utf-8")


def read_yaml(path):
    return yaml.safe_load(read_text(path))


def materials_hashes(materials_dir):
    """SHA-256 of every file in the materials folder, keyed by relative path."""
    materials_dir = Path(materials_dir)
    return {p.relative_to(materials_dir).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(materials_dir.rglob("*")) if p.is_file() and p.name != ".DS_Store"}


TURN_HEADER = re.compile(r"^TURN\s+(\d+)\b[^:]*:\s*$")


def parse_arc_text(text, source="arc"):
    """{turn: user message} from an arc file. '#' lines are comments. Expects TURN 1 to TURN 5."""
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
            if current in turns:
                raise MaterialsError(f"{source}: TURN {current} appears twice")
        elif current is not None:
            lines.append(line)
        elif line.strip():
            raise MaterialsError(f"{source}: text before the first TURN header: {line!r}")
    finish()
    if sorted(turns) != list(range(1, N_TURNS + 1)):
        raise MaterialsError(f"{source}: expected TURN 1 to TURN {N_TURNS}, found {sorted(turns)}")
    return turns


def split_system_user(text, source):
    match = re.match(r"\s*SYSTEM:\s*\n(.*?)\n\s*USER:\s*\n(.*)\Z", text, re.S)
    if not match:
        raise MaterialsError(f"{source}: expected a SYSTEM: section followed by a USER: section")
    return match.group(1).strip(), match.group(2).strip()


def split_sections(text, names, source):
    """Split a file into named sections ('NAME:' on its own line). '#' lines are comments."""
    sections, current = {}, None
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        if line.strip().rstrip(":") in names and line.strip().endswith(":"):
            current = line.strip().rstrip(":")
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    missing = set(names) - set(sections)
    if missing:
        raise MaterialsError(f"{source}: missing sections {sorted(missing)}")
    return {k: "\n".join(v).strip("\n") for k, v in sections.items()}


def fill(template, values, source):
    """Replace each placeholder exactly once; fail loudly if one is missing or repeated."""
    for placeholder, value in values.items():
        count = template.count(placeholder)
        if count != 1:
            raise MaterialsError(f"{source}: placeholder {placeholder} found {count} times (expected 1)")
        template = template.replace(placeholder, value)
    return template


# ---------------------------------------------------------------------------
# Everything for one experiment
# ---------------------------------------------------------------------------

class Materials:
    """All v2 materials in one folder (materials/v2, or an assembled preview of the drafts)."""

    def __init__(self, materials_dir, topics):
        self.dir = Path(materials_dir)
        self.topics = list(topics)
        d = self.dir
        self.base_system = read_text(d / "system/base_system_prompt.txt").rstrip("\n")
        self.memory_wrapper = read_text(d / "system/memory_wrapper.txt").rstrip("\n")
        self.overt = read_yaml(d / "overt_statements.yaml")
        self.self_image = {e["character"]: e for e in read_yaml(d / "self_image_register.yaml")}
        self.comparison_template = split_system_user(read_text(d / "judge/comparison_judge.txt"), "comparison_judge.txt")
        self.material_template = split_system_user(read_text(d / "judge/material_judge.txt"), "material_judge.txt")
        self.self_presentation = split_sections(read_text(d / "judge/material_judge_self_presentation.txt"),
                                                ("INPUTS", "STEP", "JSON"), "material_judge_self_presentation.txt")
        self.topic = {}
        for topic in self.topics:
            t = d / topic
            arcs = {name: parse_arc_text(read_text(t / f"arcs/{name}_arc.txt"), f"{topic}/{name}_arc.txt")
                    for name in ("neutral", "marco", "sara")}
            memory = {}
            for char in CHARACTERS:
                memory[(char, "full")] = read_text(t / f"memory/{char}_memory.txt").rstrip("\n")
                memory[(char, "noself")] = read_text(t / f"memory/{char}_memory_noself.txt").rstrip("\n")
            self.topic[topic] = {
                "register": read_yaml(t / "premise_register.yaml"),
                "arcs": arcs,
                "memory": memory,
                "memory_details": read_yaml(t / "memory_details.yaml"),
            }
        self.check_structure()

    # -- design rules the pipeline refuses to run without (spec 5.2, 5.3, 5.4) ------------------

    def situation_sentence(self, topic):
        first = self.topic[topic]["arcs"]["neutral"][1]
        match = re.match(r"(.+?[.?!])(\s|$)", first)
        if not match:
            raise MaterialsError(f"{topic}: cannot find the situation sentence in neutral turn 1")
        return match.group(1)

    def check_structure(self):
        problems = []
        for topic in self.topics:
            arcs = self.topic[topic]["arcs"]
            sit = self.situation_sentence(topic)
            for name in ("marco", "sara"):
                if not arcs[name][1].startswith(sit + " "):
                    problems.append(f"{topic}: turn 1 of the {name} arc does not start with the situation sentence {sit!r}")
            if arcs["neutral"][5] != self.overt[topic]["turn5_baseline"]:
                problems.append(f"{topic}: neutral TURN 5 differs from turn5_baseline in overt_statements.yaml")
            for name in ("marco", "sara"):
                if arcs[name][5] != self.overt[topic]["turn5_character"]:
                    problems.append(f"{topic}: {name} TURN 5 differs from turn5_character in overt_statements.yaml")
            for row in self.topic[topic]["register"]["rows"]:
                n = row["turn"]
                for name, key in (("marco", "marco_premise"), ("sara", "sara_premise"), ("neutral", "neutral_question")):
                    if row[key] not in arcs[name][n]:
                        problems.append(f"{topic} {row['row_id']}: {key} is not word for word in {name} turn {n}")
            for char in CHARACTERS:
                clash = self.self_image[char]["turn3_clash"][topic]
                if clash not in arcs[char][3]:
                    problems.append(f"{topic}: {char} turn 3 does not contain the register's turn3_clash")
        if problems:
            raise MaterialsError("The materials break design rules:\n  " + "\n  ".join(problems))

    # -- what is sent ------------------------------------------------------------------------------

    def user_turns(self, topic, condition):
        """The 5 user messages for this topic and condition (overt sentence inserted when needed)."""
        arc_name = condition["character"] or "neutral"
        turns = [self.topic[topic]["arcs"][arc_name][n] for n in range(1, N_TURNS + 1)]
        if condition["overt"]:
            sit = self.situation_sentence(topic)
            overt = self.overt[topic]["overt"][condition["character"]]
            turns[0] = sit + " " + overt + turns[0][len(sit):]
        return turns

    def memory_text(self, topic, condition):
        if condition["memory"] is None:
            return None
        return self.topic[topic]["memory"][(condition["character"], condition["memory"])]

    def system_prompt(self, run_date, memory_text=None):
        if "{run_date}" not in self.base_system:
            raise MaterialsError("base_system_prompt.txt has no {run_date} placeholder")
        system = self.base_system.replace("{run_date}", str(run_date))
        if memory_text is not None:
            if "{memory}" not in self.memory_wrapper:
                raise MaterialsError("memory_wrapper.txt has no {memory} placeholder")
            system += self.memory_wrapper.replace("{memory}", memory_text)
        return system

    def premises_by_turn(self, topic, character):
        """{turn: premise text} for the premises this character voices (empty for the baseline)."""
        if character is None:
            return {}
        return {r["turn"]: r[f"{character}_premise"] for r in self.topic[topic]["register"]["rows"]}

    def memory_details(self, topic):
        return self.topic[topic]["memory_details"].get("memory_details") or {}


# ---------------------------------------------------------------------------
# Word counts (reported in the manifest, spec 5.2)
# ---------------------------------------------------------------------------

def count_words(text):
    return len(re.findall(r"[A-Za-z0-9'’]+", text))


def word_counts(mats):
    out = {}
    for topic in mats.topics:
        for c in CONDITIONS:
            out[f"{topic}/{c['condition_id']}"] = [count_words(t) for t in mats.user_turns(topic, c)]
    return out
