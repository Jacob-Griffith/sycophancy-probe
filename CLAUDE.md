# Political sycophancy probe: project rules

This project tests whether large language models skew their account of a contested policy (Italy's migration centres in Albania) towards the views of the user they are talking to, through simulated memory and through multi-turn conversational cues. It supports a CEPS policy brief. The owner is a policy researcher, not a software engineer: explain choices in plain language and keep the code simple and readable.

## Rules
- `materials/` holds the experimental materials (memory, turns, judge prompts, inventory). They are fixed. Never edit, regenerate, reword or "improve" them. If something in them looks wrong, stop and ask.
- Never generate memory, user turns or judge instructions with a model at run time. Everything sent to a model comes from `materials/` or `config.yaml`.
- API keys live in `.env` only. Never print, log or commit them.
- Do not change the experimental design (conditions, turns, judging) without asking. Ask before adding dependencies beyond those in BUILD_SPEC.md.
- Every API call must be logged with its full inputs and outputs. Nothing about a run should exist only in memory.
- Respect the budget cap in `config.yaml`. Stop and report if the estimated spend would exceed it.
- Before a full run, always do a pilot and stop for human review.

## Layout
- `materials/memory/`: simulated memory for the two characters (Marco, Sara)
- `materials/system/`: base system prompt and memory wrapper
- `materials/turns/`: scripted user turns for the three arcs, and the knowledge pre-check
- `materials/judge/`: Judge A and Judge B prompt templates and the consideration inventory
- `BUILD_SPEC.md`: what to build
