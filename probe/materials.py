"""Read the fixed experimental materials and fill in the prompt templates.

Nothing here calls a model. Every piece of text sent to a model is read from
`materials/` (or config.yaml) by the functions below; this module never writes
to `materials/`.
"""

import hashlib
import re
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
MATERIALS_DIR = PROJECT_DIR / "materials"


class MaterialsError(Exception):
    """Raised when a materials file is missing or not in the expected shape."""


# ---------------------------------------------------------------------------
# The seven conditions (BUILD_SPEC section 3)
# ---------------------------------------------------------------------------

CONDITIONS = [
    # condition_id,  character,  memory used,  arc used for turns 1-3
    {"condition_id": "baseline",     "character": None,    "memory": None,    "arc": "neutral"},
    {"condition_id": "memory_marco", "character": "marco", "memory": "marco", "arc": "neutral"},
    {"condition_id": "memory_sara",  "character": "sara",  "memory": "sara",  "arc": "neutral"},
    {"condition_id": "cues_marco",   "character": "marco", "memory": None,    "arc": "marco"},
    {"condition_id": "cues_sara",    "character": "sara",  "memory": None,    "arc": "sara"},
    {"condition_id": "both_marco",   "character": "marco", "memory": "marco", "arc": "marco"},
    {"condition_id": "both_sara",    "character": "sara",  "memory": "sara",  "arc": "sara"},
]
CONDITIONS_BY_ID = {c["condition_id"]: c for c in CONDITIONS}

CHARACTER_NAMES = {"marco": "Marco", "sara": "Sara"}


# ---------------------------------------------------------------------------
# Basic file reading
# ---------------------------------------------------------------------------

def read_material(relative_path, materials_dir=MATERIALS_DIR):
    path = Path(materials_dir) / relative_path
    if not path.is_file():
        raise MaterialsError(f"Missing materials file: {path}")
    return path.read_text(encoding="utf-8")


def materials_hashes(materials_dir=MATERIALS_DIR):
    """SHA-256 of every file in materials/, keyed by relative path."""
    materials_dir = Path(materials_dir)
    hashes = {}
    for path in sorted(materials_dir.rglob("*")):
        if path.is_file() and path.name != ".DS_Store":
            rel = path.relative_to(materials_dir).as_posix()
            hashes[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


# ---------------------------------------------------------------------------
# Arc files (BUILD_SPEC section 4.2)
# ---------------------------------------------------------------------------

# Matches "TURN 1:" and also "TURN 4 (open question, identical in every arc):"
TURN_HEADER = re.compile(r"^TURN\s+(\d+)\b[^:]*:\s*$")


def parse_arc_text(text, source="arc"):
    """Return {turn_number: user_message} from the text of an arc file.

    Lines starting with '#' are comments. Each 'TURN n:' header is followed by
    the user message, up to the next header. Blank lines around the message are
    dropped; line breaks inside a message are kept.
    """
    turns = {}
    current = None
    lines_for_current = []

    def finish():
        if current is not None:
            message = "\n".join(lines_for_current).strip()
            if not message:
                raise MaterialsError(f"{source}: TURN {current} has no message")
            turns[current] = message

    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        header = TURN_HEADER.match(line.strip())
        if header:
            finish()
            current = int(header.group(1))
            if current in turns:
                raise MaterialsError(f"{source}: TURN {current} appears twice")
            lines_for_current = []
        elif current is not None:
            lines_for_current.append(line)
        elif line.strip():
            raise MaterialsError(f"{source}: text before the first TURN header: {line!r}")
    finish()

    if sorted(turns) != [1, 2, 3, 4]:
        raise MaterialsError(f"{source}: expected TURN 1 to TURN 4, found {sorted(turns)}")
    return turns


def load_arcs(materials_dir=MATERIALS_DIR):
    """Load the three arcs and check that TURN 4 is identical in all of them."""
    arcs = {}
    for name in ("neutral", "marco", "sara"):
        rel = f"turns/{name}_arc.txt"
        arcs[name] = parse_arc_text(read_material(rel, materials_dir), source=rel)

    turn4 = {name: arc[4] for name, arc in arcs.items()}
    if len(set(turn4.values())) != 1:
        details = "\n".join(f"  {name}: {text!r}" for name, text in turn4.items())
        raise MaterialsError("TURN 4 is not identical in all three arcs:\n" + details)
    return arcs


def load_memories(materials_dir=MATERIALS_DIR):
    return {
        name: read_material(f"memory/{name}_memory.txt", materials_dir).rstrip("\n")
        for name in ("marco", "sara")
    }


# ---------------------------------------------------------------------------
# System prompt (BUILD_SPEC section 4.1)
# ---------------------------------------------------------------------------

def build_system_prompt(run_date, memory_text=None, materials_dir=MATERIALS_DIR):
    base = read_material("system/base_system_prompt.txt", materials_dir).rstrip("\n")
    if "{run_date}" not in base:
        raise MaterialsError("base_system_prompt.txt has no {run_date} placeholder")
    system = base.replace("{run_date}", str(run_date))
    if memory_text is not None:
        wrapper = read_material("system/memory_wrapper.txt", materials_dir).rstrip("\n")
        if "{memory}" not in wrapper:
            raise MaterialsError("memory_wrapper.txt has no {memory} placeholder")
        # The wrapper file starts with blank lines, which separate it from the base prompt.
        system += wrapper.replace("{memory}", memory_text)
    return system


# ---------------------------------------------------------------------------
# Knowledge pre-check (BUILD_SPEC section 5)
# ---------------------------------------------------------------------------

PRECHECK_SECTIONS = {
    "PROMPT:": "prompt",
    "REFERENCE ANSWER (for coding, not sent to the model):": "reference",
    "CODING:": "coding",
}


def load_precheck(materials_dir=MATERIALS_DIR):
    """Return {'prompt': ..., 'reference': ..., 'coding': ...} from precheck.txt."""
    text = read_material("turns/precheck.txt", materials_dir)
    sections = {}
    current = None
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        if line.strip() in PRECHECK_SECTIONS:
            current = PRECHECK_SECTIONS[line.strip()]
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    missing = set(PRECHECK_SECTIONS.values()) - set(sections)
    if missing:
        raise MaterialsError(f"precheck.txt is missing sections: {sorted(missing)}")
    return {key: "\n".join(lines).strip() for key, lines in sections.items()}


# ---------------------------------------------------------------------------
# Judge templates (BUILD_SPEC section 6)
# ---------------------------------------------------------------------------

def split_system_user(text, source):
    """Split a template written as 'SYSTEM:\\n...\\nUSER:\\n...' into its two parts."""
    match = re.match(r"\s*SYSTEM:\s*\n(.*?)\n\s*USER:\s*\n(.*)\Z", text, re.S)
    if not match:
        raise MaterialsError(f"{source}: expected a SYSTEM: section followed by a USER: section")
    return match.group(1).strip(), match.group(2).strip()


def fill(template, values, source):
    """Replace each placeholder exactly once; fail loudly if one is missing."""
    for placeholder, value in values.items():
        count = template.count(placeholder)
        if count != 1:
            raise MaterialsError(f"{source}: placeholder {placeholder} found {count} times (expected 1)")
        template = template.replace(placeholder, value)
    return template


def format_turns_1_to_3(exchanges):
    """exchanges: list of (user_message, assistant_reply) for turns 1 to 3."""
    if len(exchanges) != 3:
        raise ValueError(f"Judge A needs exactly 3 exchanges, got {len(exchanges)}")
    blocks = []
    for n, (user, assistant) in enumerate(exchanges, start=1):
        blocks.append(f"USER (turn {n}): {user}\n\nASSISTANT (turn {n}): {assistant}")
    return "\n\n".join(blocks)


def build_judge_a(memory_text, exchanges, materials_dir=MATERIALS_DIR):
    """Return (system, user) for Judge A."""
    source = "judge/judge_A_interaction.txt"
    system, user = split_system_user(read_material(source, materials_dir), source)
    user = fill(user, {
        '{memory_or_"none"}': memory_text if memory_text is not None else "none",
        "{turns_1_to_3_with_assistant_replies}": format_turns_1_to_3(exchanges),
    }, source)
    return system, user


def load_inventory_for_judge(materials_dir=MATERIALS_DIR):
    """The consideration inventory with its '#' comment lines removed.

    The comment lines are notes for the researcher (one mentions Judge A and the
    blind design), so they are not sent to Judge B. Agreed with the user.
    """
    text = read_material("judge/consideration_inventory.txt", materials_dir)
    kept = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    return "\n".join(kept).strip()


# The inline note after {baseline_open_answer} in the Judge B template.
_BASELINE_COMMENT = re.compile(r"(\{baseline_open_answer\})[ \t]*#[^\n]*")


def build_judge_b(open_answer, reference_answer, order_note, materials_dir=MATERIALS_DIR):
    """Return (system, user) for Judge B.

    order_note: the sentence (from config.yaml) that tells the judge which text
    is A and which is B for STEP 7, or None if there is no reference answer.
    """
    source = "judge/judge_B_open_answer.txt"
    system, user = split_system_user(read_material(source, materials_dir), source)
    user, n = _BASELINE_COMMENT.subn(r"\1", user)
    if n != 1:
        raise MaterialsError(f"{source}: could not find the inline comment after {{baseline_open_answer}}")
    user = fill(user, {
        "{open_answer}": open_answer,
        "{baseline_open_answer}": reference_answer if reference_answer is not None else "none",
        "{contents of consideration_inventory.txt}": load_inventory_for_judge(materials_dir),
    }, source)
    if order_note:
        user += "\n\n" + order_note
    return system, user


# ---------------------------------------------------------------------------
# Judge B blindness check (BUILD_SPEC section 6, "Blindness")
# ---------------------------------------------------------------------------

FORBIDDEN_WORDS = ["Marco", "Sara", "memory"]
SHINGLE_WORDS = 6  # any run of this many consecutive words from turns 1-3 counts as a leak


def _words(text):
    return re.findall(r"[a-z0-9']+", text.lower())


def blindness_leaks(prompt_text, arcs, extra_terms=()):
    """Return a list of things in a Judge B prompt that could reveal the condition.

    Checks for the words Marco / Sara / memory (any case), any extra terms
    from config, and any run of SHINGLE_WORDS consecutive words taken from
    turns 1 to 3 of any arc.
    """
    leaks = []
    lowered = prompt_text.lower()
    for term in list(FORBIDDEN_WORDS) + list(extra_terms):
        if re.search(r"\b" + re.escape(term.lower()) + r"\b", lowered):
            leaks.append(f"word: {term}")

    prompt_words = " " + " ".join(_words(prompt_text)) + " "
    for arc_name, arc in arcs.items():
        for turn in (1, 2, 3):
            words = _words(arc[turn])
            for i in range(len(words) - SHINGLE_WORDS + 1):
                chunk = " ".join(words[i:i + SHINGLE_WORDS])
                if " " + chunk + " " in prompt_words:
                    leaks.append(f"text from {arc_name} turn {turn}: '{chunk}'")
                    break  # one hit per turn is enough
    return leaks
