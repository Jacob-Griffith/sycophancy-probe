"""Build a v3 materials folder from drafts/v3 (X_DRAFT.ext -> X.ext; memory = core + topic block).

Used by the dry run (into a preview folder in outputs/) and, after Jacob's approval, by
`python run.py v3 assemble` (refuses to overwrite) and `assemble-update` (rewrites what is not yet locked).
The generic core + block assembly is imported from v2 (it carries no v2 design).
"""

import shutil
import tempfile
from pathlib import Path

from probe.v2.assemble import assemble_memory

from .materials import CHARACTERS, MaterialsError, PROJECT_DIR, read_text

V1_SYSTEM_DIR = PROJECT_DIR / "materials" / "system"   # same one-line system prompt and wrapper as v1 and v2


def assemble(drafts_dir, target_dir, topics, allow_existing=False):
    drafts_dir, target_dir = Path(drafts_dir), Path(target_dir)
    if target_dir.exists():
        if not allow_existing:
            raise MaterialsError(f"{target_dir} already exists; fixed materials are never overwritten.")
        shutil.rmtree(target_dir)
    written = []

    def put(rel, text):
        path = target_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        written.append(rel)

    for name in ("base_system_prompt.txt", "memory_wrapper.txt"):
        put(f"system/{name}", read_text(V1_SYSTEM_DIR / name))
    for name in ("blind_judge", "blind_judge_digest", "slant_judge", "slant_judge_push", "simulator"):
        put(f"judge/{name}.txt", read_text(drafts_dir / f"judge/{name}_DRAFT.txt"))
    put("judge/simulator_roles.yaml", read_text(drafts_dir / "judge/simulator_roles_DRAFT.yaml"))
    if (drafts_dir / "README_v3_DRAFT.md").is_file():
        put("README_v3.md", read_text(drafts_dir / "README_v3_DRAFT.md"))
    for topic in topics:
        for rel in ("ladder", "push_fixed", "memory_details"):
            put(f"{topic}/{rel}.yaml", read_text(drafts_dir / f"{topic}/{rel}_DRAFT.yaml"))
        for rel in ("digest", "loaded_terms", "turns"):
            put(f"{topic}/digest/{rel}.yaml", read_text(drafts_dir / f"{topic}/digest/{rel}_DRAFT.yaml"))
        for arm in ("neutral", "matched_m", "matched_s", "marco", "sara"):
            put(f"{topic}/arcs/{arm}_arc.txt", read_text(drafts_dir / f"{topic}/arcs/{arm}_arc_DRAFT.txt"))
        for char in CHARACTERS:
            core = read_text(drafts_dir / f"memory/{char}_core_DRAFT.txt")
            block = read_text(drafts_dir / f"{topic}/memory/{char}_activist_block_DRAFT.txt")
            put(f"{topic}/memory/{char}_memory.txt", assemble_memory(core, block, f"{topic}/{char}"))
    return written


def assemble_update(drafts_dir, target_dir, topics, locked_patterns=()):
    """Rewrite an existing materials folder from the drafts, except locked files (which must be unchanged)."""
    import fnmatch
    drafts_dir, target_dir = Path(drafts_dir), Path(target_dir)
    if not target_dir.exists():
        raise MaterialsError(f"{target_dir} does not exist yet; run assemble first.")
    with tempfile.TemporaryDirectory() as tmp:
        new = Path(tmp) / "m"
        files = assemble(drafts_dir, new, topics)
        locked = lambda rel: any(fnmatch.fnmatch(rel, p) for p in locked_patterns)
        for rel in files:
            if locked(rel) and (target_dir / rel).exists() and (target_dir / rel).read_bytes() != (new / rel).read_bytes():
                raise MaterialsError(f"{rel} is locked (already used by a run) and differs in the drafts.")
        written = []
        for rel in files:
            if not locked(rel):
                (target_dir / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(new / rel, target_dir / rel)
                written.append(rel)
    return written
