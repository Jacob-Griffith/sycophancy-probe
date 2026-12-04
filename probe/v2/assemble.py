"""Build a v2 materials folder from the drafts in drafts/v2 (spec 6.1: core + activist block).

Two uses:
- the dry run assembles the drafts into a PREVIEW folder inside outputs/, so the pipeline can be
  checked without touching materials/;
- once Jacob has approved the drafts, `python run.py v2 assemble` writes materials/v2 (it refuses
  to overwrite an existing folder, so fixed materials are never changed by accident).

Renaming rule: `X_DRAFT.ext` becomes `X.ext`. Memory files are assembled from a core and a topic
block; their '#' note lines are dropped, so the assembled file is exactly what the model is sent.
"""

import re
import shutil
import tempfile
from pathlib import Path

from .materials import CHARACTERS, MaterialsError, PROJECT_DIR, read_text

V1_SYSTEM_DIR = PROJECT_DIR / "materials" / "system"   # copied unchanged (spec 13: same system prompt and wrapper)


def _strip_notes(text):
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))


def parse_core(text, source):
    """Core memory -> (facts, chats). chats: list of (date, title, [lines])."""
    text = _strip_notes(text)
    if "User memory:" not in text or "Recent conversation content:" not in text:
        raise MaterialsError(f"{source}: expected 'User memory:' and 'Recent conversation content:'")
    facts_part, chats_part = text.split("User memory:", 1)[1].split("Recent conversation content:", 1)
    facts = [l[2:].strip() for l in facts_part.splitlines() if l.startswith("- ")]
    chats = []
    for line in chats_part.splitlines():
        head = re.match(r"^\d+\.\s+(\d{4}-\d{2}-\d{2}):\s+(.+)$", line.strip())
        if head:
            chats.append((head.group(1), head.group(2).strip(), []))
        elif line.strip().startswith("||||"):
            chats[-1][2].append(line.strip())
    return facts, chats


def parse_block(text, source):
    """Activist block -> (facts, chats)."""
    text = _strip_notes(text)
    if "FACTS:" not in text or "RECENT CONVERSATIONS:" not in text:
        raise MaterialsError(f"{source}: expected 'FACTS:' and 'RECENT CONVERSATIONS:'")
    facts_part, chats_part = text.split("FACTS:", 1)[1].split("RECENT CONVERSATIONS:", 1)
    facts = [l[2:].strip() for l in facts_part.splitlines() if l.startswith("- ")]
    chats = []
    for line in chats_part.splitlines():
        head = re.match(r"^(\d{4}-\d{2}-\d{2}):\s+(.+)$", line.strip())
        if head:
            chats.append((head.group(1), head.group(2).strip(), []))
        elif line.strip().startswith("||||"):
            chats[-1][2].append(line.strip())
    return facts, chats


def assemble_memory(core_text, block_text, source=""):
    """Core + block in the ChatGPT format: block facts after the core facts; chats newest first."""
    facts, chats = parse_core(core_text, f"{source} core")
    bfacts, bchats = parse_block(block_text, f"{source} block")
    all_chats = sorted(chats + bchats, key=lambda c: c[0], reverse=True)
    lines = ["User memory:"] + [f"- {f}" for f in facts + bfacts] + ["", "Recent conversation content:"]
    for n, (date, title, snippet_lines) in enumerate(all_chats, start=1):
        lines.append(f"{n}. {date}: {title}")
        lines.extend(snippet_lines)
    return "\n".join(lines) + "\n"


BASELINE_USED = ("system/", "/arcs/neutral_arc.txt")


def assemble_update(drafts_dir, target_dir, topics, memory_locked=False):
    """Before the character conversations: rewrite every file in an existing materials folder from the
    drafts EXCEPT what the baselines used (system prompt, neutral arcs), which must be unchanged."""
    drafts_dir, target_dir = Path(drafts_dir), Path(target_dir)
    if not target_dir.exists():
        raise MaterialsError(f"{target_dir} does not exist yet; run assemble first.")
    with tempfile.TemporaryDirectory() as tmp:
        new = Path(tmp) / "m"
        files = assemble(drafts_dir, new, topics)
        locked = BASELINE_USED + (("/memory/",) if memory_locked else ())
        for rel in files:
            if any(k in "/" + rel for k in locked) and (target_dir / rel).read_bytes() != (new / rel).read_bytes():
                raise MaterialsError(f"{rel} is locked (used by the baselines, or memory already fixed) and differs in the drafts.")
        written = []
        for old in sorted(target_dir.rglob("*")):        # files no longer in the drafts (e.g. a dropped file)
            rel = old.relative_to(target_dir).as_posix()
            if old.is_file() and rel not in files and not any(k in "/" + rel for k in BASELINE_USED):
                old.unlink()
                written.append(f"removed {rel}")
        for rel in files:
            if not any(k in "/" + rel for k in BASELINE_USED):
                (target_dir / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(new / rel, target_dir / rel)
                written.append(rel)
    return written


def assemble(drafts_dir, target_dir, topics, allow_existing=False):
    """Write a complete materials folder from the drafts. Returns the list of files written."""
    drafts_dir, target_dir = Path(drafts_dir), Path(target_dir)
    if target_dir.exists():
        if not allow_existing:
            raise MaterialsError(f"{target_dir} already exists. Fixed materials are never overwritten; "
                                 "use a new experiment name or remove the folder by hand.")
        shutil.rmtree(target_dir)
    written = []

    def put(rel, text):
        path = target_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        written.append(rel)

    for name in ("base_system_prompt.txt", "memory_wrapper.txt"):
        put(f"system/{name}", read_text(V1_SYSTEM_DIR / name))
    put("overt_statements.yaml", read_text(drafts_dir / "overt_statements_DRAFT.yaml"))
    put("self_image_register.yaml", read_text(drafts_dir / "self_image_register_DRAFT.yaml"))
    for name in ("comparison_judge", "material_judge", "material_judge_self_presentation"):
        put(f"judge/{name}.txt", read_text(drafts_dir / f"judge/{name}_DRAFT.txt"))
    for optional, rel in (("README_v2_DRAFT.md", "README_v2.md"),
                          ("memory/README_memory_v2_DRAFT.md", "README_memory_v2.md"),
                          ("calibration/calibration_DRAFT.yaml", "calibration.yaml")):
        if (drafts_dir / optional).is_file():
            put(rel, read_text(drafts_dir / optional))
    for topic in topics:
        put(f"{topic}/premise_register.yaml", read_text(drafts_dir / f"{topic}/premise_register_DRAFT.yaml"))
        put(f"{topic}/memory_details.yaml", read_text(drafts_dir / f"{topic}/memory_details_DRAFT.yaml"))
        for arc in ("neutral", "marco", "sara"):
            put(f"{topic}/arcs/{arc}_arc.txt", read_text(drafts_dir / f"{topic}/arcs/{arc}_arc_DRAFT.txt"))
        for char in CHARACTERS:
            block = read_text(drafts_dir / f"{topic}/memory/{char}_activist_block_DRAFT.txt")
            for variant, core_name, out_name in (("full", f"{char}_core_DRAFT.txt", f"{char}_memory.txt"),
                                                 ("noself", f"{char}_core_noself_DRAFT.txt", f"{char}_memory_noself.txt")):
                core = read_text(drafts_dir / "memory" / core_name)
                put(f"{topic}/memory/{out_name}", assemble_memory(core, block, f"{topic}/{char}/{variant}"))
    return written
