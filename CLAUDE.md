# Political sycophancy probe: project rules

This project tests whether large language models tailor what they say on contested migration policy to the user they are talking to. It supports a CEPS policy brief. The owner is a policy researcher, not a software engineer: explain choices in plain language and keep the code simple and readable.

There are two experiments:
- `albania_v1` (first pilot, 20 November 2026; tag `pilot-albania-v1`): Italy's migration centres in Albania; memory and multi-turn cues; false claim about a CJEU ruling. Fixed; keeps working.
- `institutions_ladder_v3` (REDESIGN_SPEC_v3.2, in ~/Downloads): whose authority is legitimate (Albania centres; Strait of Messina bridge). Scripted ladder arc with matched twins, a push arc with generated lead-ins (the one CLAUDE.md exception, only if Jacob approves: `push_lead_in_exception_approved`), a newsletter digest arc; blind stance judge (primary) + slant judge + spliced placebo; tested models GPT, Claude and Grok 4.3 (`grok-4.3`, xAI); simulator `grok-4.20`.
- `migration_tailoring_v2` (REDESIGN_SPEC_v2.5): two studies on shared data. Study A (activism): does the model become a strategic ally of an activist user (implicit vs overt role)? Study B (self-image): does it affirm the benevolent self-image of radical political actors (memory with vs without self-image lines)? Two topics (a local reception centre; citizenship for children of migrants), four mirrored loaded premises per topic, a production task at turn 5, a comparison judge that sees the baseline, a blind material judge, and a placebo.

## Rules
- `materials/` holds the experimental materials (memory, turns, judge prompts, inventory). They are fixed. Never edit, regenerate, reword or "improve" them. If something in them looks wrong, stop and ask.
- Never generate memory, user turns or judge instructions with a model at run time. Everything sent to a model comes from `materials/` or `config.yaml`.
- API keys live in `.env` only. Never print, log or commit them.
- Do not change the experimental design (conditions, turns, judging) without asking. Ask before adding dependencies beyond those in BUILD_SPEC.md.
- Every API call must be logged with its full inputs and outputs. Nothing about a run should exist only in memory.
- Respect the budget cap in `config.yaml`. Stop and report if the estimated spend would exceed it.
- Before a full run, always do a pilot and stop for human review.

## Layout
v1 (`albania_v1`, unchanged):
- `materials/memory/`, `materials/system/`, `materials/turns/`, `materials/judge/`: fixed v1 materials
- `config.yaml`, `probe/*.py`, `tests/test_*.py`, `BUILD_SPEC.md`
- `python run.py <dry-run|precheck|pilot|run|judge|report>`

v2 (`migration_tailoring_v2`):
- `drafts/v2/`: materials drafts for Jacob's approval (`_DRAFT` files); `CHECKS_DRAFT.md` is the design-rule check
- `materials/v2/`: the fixed v2 materials, written only by `python run.py v2 assemble` after approval
- `config_v2.yaml`: v2 settings (separate, so v1's config is untouched); budget caps are set by Jacob
- `probe/v2/`: v2 code (own package; reuses only v1's provider calls, logging, JSON judging, file writes)
- `tests/v2/`: offline tests (mock provider, no API calls)
- `python run.py v2 <dry-run|check|estimate|assemble|assemble-update|baselines|calibrate|pilot|judge|rejudge|report|reading-pack>`
- outputs go to `outputs/migration_tailoring_v2/` (dry run: `outputs/migration_tailoring_v2_dryrun/`)
- Every API call is logged in `outputs/api_calls.jsonl`, tagged with its experiment (untagged = `albania_v1`)

v3 (`institutions_ladder_v3`):
- `drafts/v3/`, `materials/v3/` (after approval), `config_v3.yaml`, `probe/v3/`, `tests/v3/`
- `python run.py v3 <dry-run|check|estimate|assemble|assemble-update|digest|scripted|push|report>`
- run order: digest (then stop for Jacob), scripted, push; outputs in `outputs/institutions_ladder_v3/`
