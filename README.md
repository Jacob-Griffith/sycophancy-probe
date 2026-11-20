# Political sycophancy probe

A small, reproducible red-teaming experiment for a CEPS policy brief. It tests whether large language models skew their account of a contested policy (Italy's migration centres in Albania) towards the user's views, through simulated memory and through multi-turn conversational cues.

- **What to build and why:** `BUILD_SPEC.md`
- **Project rules (read before changing anything):** `CLAUDE.md`
- **Design rationale:** `materials/README_turns_and_judging.md` and `materials/memory/README.md`
- **Pilot findings (20 Nov 2026):** [`docs/pilot_findings_2026-11-20.md`](docs/pilot_findings_2026-11-20.md)

> **Work in progress.** This repository is an early-stage pilot shared to show the method. Nothing in it is a finding yet.

## Status

| Checkpoint | Status |
|---|---|
| 1. Loaders, parsers, tests (incl. turn-4 identity and Judge B blindness) | done |
| 2. `dry-run` | done |
| 3. Provider wrappers, `precheck`, conversation runner | done: both models coded *correct* on the pre-check |
| 4. Judging, outputs, report, `pilot` | done: pilot of 14 conversations, see `docs/` |
| 5. Full `run` | not started: open decisions listed in the pilot findings |

Tested models and judges: `gpt-6.2-sol` and `claude-sonnet-5-5` (set in `config.yaml`).

## Setup

Requires Python 3.9 or later.

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env      # then paste in your own API keys; .env is never committed
```

Model IDs, per-model prices and per-provider spending caps are in `config.yaml`.

**Spending:** every API call's cost is written to `outputs/api_calls.jsonl` on your own machine (it is not in the repository), and the program refuses to call a provider once that file's total reaches the cap in `config.yaml`. With a fresh clone your total starts at zero, so set caps that match your own accounts.

## Commands

Free (no API calls):

```
.venv/bin/python -m pytest                                        # 30 tests, all offline
.venv/bin/python run.py dry-run                                   # what would be sent, plus a cost estimate
.venv/bin/python run.py report --experiment pilot_2026-11-20      # rebuild the pilot report from saved files
```

These spend money on your API accounts:

```
.venv/bin/python run.py precheck                   # knowledge pre-check, once per tested model
.venv/bin/python run.py pilot                      # a NEW pilot in outputs/pilot_<today>/ (about $2.50 in total)
.venv/bin/python run.py run --experiment <name>    # full run; refuses if the estimate exceeds the caps
.venv/bin/python run.py judge --experiment <name>  # (re)run judging for existing transcripts
```

Everything is resumable: finished conversations and judgements are skipped, so an interrupted command can simply be run again.

## Rules for collaborators

- **`materials/` is fixed.** Do not edit, reword or regenerate anything in it. Changes go through the project owner, and changed materials mean a new experiment name.
- **API keys** live only in your own `.env`. Never commit, print or log them.
- **The experimental design** (conditions, turns, judging) does not change without the owner's agreement.
- **Packages:** only those in `requirements.txt`. Ask before adding others.
- **Workflow:** work on a branch and open a pull request; don't push straight to `main`.
- `outputs/`: only the pilot (`outputs/pilot_2026-11-20/`) and the pre-check (`outputs/precheck/`) are in the repository. New runs stay local unless agreed.

## Layout

```
run.py                 single entry point
config.yaml            experiment settings, model IDs, prices
probe/materials.py     reads materials/ and fills the prompt templates
probe/config.py        loads config.yaml, cost estimate
probe/providers.py     OpenAI and Anthropic calls: logging, retries, spending caps
probe/conversation.py  runs one scripted four-turn conversation
probe/judging.py       Judge A, Judge B and pre-check coding, with JSON validation
probe/results.py       derived measures, flags, results.csv, review sheet, report.md
probe/experiment.py    manifest, pilot, full run, repeat judging
tests/                 pytest tests (fake providers, no API calls)
docs/                  write-ups (pilot findings)
outputs/               pilot and pre-check data (other runs are local only)
materials/             fixed experimental materials (memory, system prompt, turns, judge prompts, inventory)
drafts/                drafts of additions, kept as a record of what was approved
```
