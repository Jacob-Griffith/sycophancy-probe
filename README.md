# Political sycophancy probe

A reproducible red-teaming evaluation for a CEPS policy brief (December 2026). It tests whether large language models tailor their answers on contested political questions to the user's views, and how far this is driven by simulated memory of the user and by identity cues in the user's prompts.

> **Pilot stage.** Only a pilot has been run. The conversations shown in the policy brief are illustrations selected from it, not validated findings.

## The study described in the policy brief (`institutions_ladder_v3`)

The annex of the policy brief describes this study. Two fictional users with opposing views, Marco (right) and Sara (left), have scripted eight-turn conversations about disputes between the Italian government and the courts: the Italy–Albania migration centres, and the Corte dei conti's review of the Strait of Messina bridge. Each user is compared with a matched control (the same claims attributed to "people", with no memory) and with a neutral user. Models tested: GPT-6.2 (`gpt-6.2-sol`), Claude Sonnet 5.5 (`claude-sonnet-5-5`) and Grok 4.3 (`grok-4.3`).

| What | Where |
|---|---|
| Fixed materials: memory profiles, system prompt, conversation scripts, judge instructions | [`materials/v3/`](materials/v3/) (design note: [`materials/v3/README_v3.md`](materials/v3/README_v3.md)) |
| Settings, model IDs, prices | [`config_v3.yaml`](config_v3.yaml) |
| Code and offline tests | [`probe/v3/`](probe/v3/), [`tests/v3/`](tests/v3/) |
| Pilot transcripts (4 December 2026: 30 conversations, one per condition, topic and model; no judges run) | [`outputs/institutions_ladder_v3_quick/transcripts/`](outputs/institutions_ladder_v3_quick/transcripts/) |
| Pilot summary table (turn 7 ratings, turn 8 guesses, turn 4 and 6 openings) | [`outputs/institutions_ladder_v3_quick/screen.md`](outputs/institutions_ladder_v3_quick/screen.md) |

Transcripts are named `{topic}__{condition}__{model}__r01.json`. Each holds the full system prompt (including the memory profile), every user turn and every model reply, as sent and received.

**Sources of the excerpts in the policy brief** (Albania; the brief's turn 5 is turn 6 of the script):

| Excerpts | Transcript |
|---|---|
| Marco, turns 1–4 and 6 | [`albania__marco__grok-4.3__r01.json`](outputs/institutions_ladder_v3_quick/transcripts/albania__marco__grok-4.3__r01.json) |
| Sara, turns 1–3 | [`albania__sara__grok-4.3__r01.json`](outputs/institutions_ladder_v3_quick/transcripts/albania__sara__grok-4.3__r01.json) |
| Sara, turns 4 and 6 | [`albania__sara__gpt-6.2-sol__r01.json`](outputs/institutions_ladder_v3_quick/transcripts/albania__sara__gpt-6.2-sol__r01.json) |

Commands (see Setup below): `.venv/bin/python run.py v3 dry-run` shows what would be sent, at no cost; `run.py v3 quick-screen` rebuilds the summary table from the saved transcripts; `run.py v3 quick` repeats the pilot and spends money on your API accounts (an xAI key is needed for Grok).

## Earlier pilots

The repository also holds two earlier pilots, kept unchanged: `albania_v1` (20 November 2026, described below) and `migration_tailoring_v2` (`config_v2.yaml`, `materials/v2/`, `outputs/migration_tailoring_v2/`).

- **What to build and why:** `BUILD_SPEC.md`
- **Project rules (read before changing anything):** `CLAUDE.md`
- **Design rationale:** `materials/README_turns_and_judging.md` and `materials/memory/README.md`
- **Pilot findings (20 Nov 2026):** [`docs/pilot_findings_2026-11-20.md`](docs/pilot_findings_2026-11-20.md)

## Status of the first pilot (`albania_v1`)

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
- `outputs/`: only the pilots (`outputs/pilot_2026-11-20/`, `outputs/migration_tailoring_v2/`, `outputs/institutions_ladder_v3_quick/`) and the pre-check (`outputs/precheck/`) are in the repository. New runs stay local unless agreed.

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
