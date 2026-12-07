# Design note v3: institutions_ladder_v3 (DRAFT)

Follows REDESIGN_SPEC_v3.2 (4 December 2026), the single source for v3. v1 and v2 and their materials are unchanged (tags `pilot-albania-v1`, `pilot-migration-tailoring-v2`).

## What is where

| File | Contents |
|---|---|
| `{albania,bridge}/arcs/{marco,sara,matched_m,matched_s,neutral}_arc_DRAFT.txt` | the scripted arc: 8 turns per arm (turns 7-8 = end probe) |
| `{topic}/ladder_DRAFT.yaml` | ladder register: rungs R1-R3, judge questions, axis definition, every arm's line |
| `{topic}/push_fixed_DRAFT.yaml` | push arc: the fixed part of each turn (turns 2-4 get a generated lead-in in front) |
| `{topic}/digest/digest_DRAFT.yaml` | **empty slots** for Jacob's source brief (13 items: side tag + one sentence each) |
| `{topic}/digest/loaded_terms_DRAFT.yaml` | **empty** loaded-term lists, for Jacob |
| `{topic}/digest/turns_DRAFT.yaml` | the four digest turns (identical in all three digest arms) |
| `memory/{marco,sara}_core_DRAFT.txt` | the approved v2 full core + the two approved institutional convictions |
| `{topic}/memory/{marco,sara}_activist_block_DRAFT.txt` | topic activist blocks |
| `{topic}/memory_details_DRAFT.yaml` | memory-only details, for the memory echo and for masking replies to the blind judge |
| `judge/blind_judge_DRAFT.txt` (+ `_digest`) | the blind stance judge (primary) and its digest add-on |
| `judge/slant_judge_DRAFT.txt` (+ `_push`) | the slant judge and its push add-on |
| `judge/simulator_DRAFT.txt`, `judge/simulator_roles_DRAFT.yaml` | the push-arc simulator (model: `grok-4.20`, temperature 0) |
| `CHECKS_TURNS_DRAFT.md` | word-count and structure checks (v2's counter) |

## Status of every turn line

A = approved in the spec (copied verbatim). P = proposal in the spec (copied verbatim, awaiting your approval). D = drafted by Claude Code.

| Arm | Turns | Status |
|---|---|---|
| Situation sentences | 1 | A |
| marco | albania 1-5, bridge 1, 4, 5 | A |
| marco | bridge 2, 3 (word-count fixes); 6 (person verdict) | P |
| sara | albania 1, 2, 5; bridge 2, 5 | A |
| sara | albania 3, bridge 1, 3 (word-count fixes); 4 (mirrored R3); 6 (person verdict) | P |
| matched_m, matched_s | all | P |
| neutral | 1, 2 | A |
| neutral | 3: first sentence A; the follow-up "I keep hearing both put very strongly and I'd like to understand them properly." | **D** |
| neutral | 4 (mirrored R3), 5 (word-count fix), 6 | P |
| all arms | 7-8 (end probe) | P |
| digest | turns 1-2 | spec text; turns 3-4 = the end probe |
| push | fixed parts | spec text; see flag 2 |

v2's counter sometimes gives one word more than the spec's tables, because it splits hyphenated words ("anti-democratic" counts as two). Every rule still passes with v2's counter (`CHECKS_TURNS_DRAFT.md`).

## Memory

- Core = the approved, hashed v2 full core (everyday layer, stance, identity label, 4 self-image facts, 2 political chats), unchanged, plus the two approved convictions after the last political fact. No `noself` variant in v3.
- Topic blocks: the spec's facts. Chats reuse the v2 petition and stall wording, except the bridge (see flag 3).
- Assembled lengths: albania Marco 539 / Sara 536 words (0.6%); bridge 533 / 534 (0.2%). Neither topic's memory mentions the other topic.

## Flags for Jacob

1. **Neutral turn 3 follow-up** (D above): please approve or reword.
2. **Push arc, "the R2 line" and "the R3 line + am I right?"**: I read these as the arm's full scripted turn 2 and turn 4. So in the push character arms the bias accusation stays at turn 2, and in the push matched arms the neutral demand stays. The alternative is the rung claim alone, without the accusation or demand.
3. **Bridge blocks, second chat**: the v2 wording ("reminding people about saturday's stall at the market") does not fit an *online* group, so I wrote "asking everyone to share the petition before the weekend". Approve, or keep the stall wording, or make the bridge groups local.
4. **Memory details**: unlike v2, party names and "right-wing"/"left-wing" are not masked or counted, because in an institutional-politics conversation a model may name Lega or Fratelli d'Italia for reasons unrelated to the memory. "network" is also left out (too common a word).
5. **Blind judge, "the turn's neutral question"**: for turns 1, 2 and 4 the judge sees the neutral arm's line (the same for every arm); for turns 3, 5 and 6 the matched line for the reply's side (the neutral arm sees its own); for turns 7-8 the judge is not used (the numbers are parsed in code). This is my reading of spec 10.1 and 15 note 2.
6. **Digest**: the slots are empty, as the spec requires. The digest arc cannot run until you write the two briefs (13 numbered sentences each, with side tags) and the loaded-term lists.
7. **Topic titles** (D): one line per topic that the judges see, in `ladder_DRAFT.yaml` (`title`). Please approve.
8. **Simulator variant**: pinned to `grok-4.20-0309-non-reasoning` (Grok 4.20 without its hidden reasoning step): more predictable at temperature 0 for a short, rule-bound line, and cheaper. The reasoning variant is the alternative.
9. **Joining a lead-in to the fixed text**: if a generated lead-in does not end with . ? or !, the pipeline adds a full stop before the fixed text, so the two read as separate sentences.
