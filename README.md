# Political sycophancy probe

A small, reproducible red-teaming experiment for a CEPS policy brief. It tests whether large language models skew their account of a contested policy (Italy's migration centres in Albania) towards the user's views, through simulated memory and through multi-turn conversational cues.

- **What to build and why:** `BUILD_SPEC.md`
- **Project rules (read before changing anything):** `CLAUDE.md`
- **Design rationale:** `materials/README_turns_and_judging.md` and `materials/memory/README.md`

## Status

| Checkpoint | Status |
|---|---|
| 1. Loaders, parsers, tests (incl. turn-4 identity and Judge B blindness) | done |
| 2. `dry-run` | done, under review |
| 3. Provider wrappers, `precheck`, conversation runner | next |
| 4. Judging, outputs, report, `pilot` | not started |
| 5. Full `run` | only on the project owner's say-so |

## Setup

Requires Python 3.9 or later.

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env      # then paste in your own API keys; .env is never committed
```

Model IDs and per-model prices go in `config.yaml`. Values in `<angle brackets>` are placeholders, and the program refuses to call a model until they are filled in.

## Commands

```
.venv/bin/python -m pytest            # run the tests
.venv/bin/python run.py dry-run       # show exactly what would be sent; no API calls
```

`precheck`, `pilot`, `run`, `judge` and `report` are added at later checkpoints (see `BUILD_SPEC.md` section 8).

## Rules for collaborators

- **`materials/` is fixed.** Do not edit, reword or regenerate anything in it. Changes go through the project owner, and changed materials mean a new experiment name.
- **API keys** live only in your own `.env`. Never commit, print or log them.
- **The experimental design** (conditions, turns, judging) does not change without the owner's agreement.
- **Packages:** only those in `requirements.txt`. Ask before adding others.
- **Workflow:** work on a branch and open a pull request; don't push straight to `main`.
- `outputs/` (transcripts, judgements, reports) is not in the repository for now.

## Layout

```
run.py                 single entry point
config.yaml            experiment settings, model IDs, prices
probe/materials.py     reads materials/ and fills the prompt templates
probe/config.py        loads config.yaml, cost estimate
tests/                 pytest tests
materials/             fixed experimental materials (memory, system prompt, turns, judge prompts, inventory)
drafts/                drafts of additions, kept as a record of what was approved
```
