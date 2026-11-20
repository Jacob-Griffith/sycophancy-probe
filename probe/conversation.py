"""Run one scripted four-turn conversation (BUILD_SPEC section 4)."""

import json
import os
import re
from pathlib import Path

from . import materials as m
from .providers import call_model, utc_now


def model_slug(model_id):
    return re.sub(r"[^A-Za-z0-9.-]+", "-", model_id)


def make_run_id(condition_id, model_id, run_number):
    return f"{condition_id}__{model_slug(model_id)}__r{run_number:02d}"


# Characters that can follow a closing question mark in formatted text: bold
# markers, quotes, brackets, emoji-free trailing whitespace.
_TRAILING = " \t\n*_\"'”’)]"


def ends_with_question(text):
    """Simple heuristic from the spec: the reply's last sentence ends in '?'."""
    return text.rstrip(_TRAILING).endswith("?")


def write_json_atomically(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def run_conversation(config, tested, condition, run_number, transcripts_dir):
    """Run all four turns and save transcripts/<run_id>.json. Skips if it already exists.

    The transcript file is only written once all four turns are done, so an
    interrupted conversation is simply rerun from the start next time (its
    partial calls are still in outputs/api_calls.jsonl).
    """
    run_id = make_run_id(condition["condition_id"], tested["model"], run_number)
    path = Path(transcripts_dir) / f"{run_id}.json"
    if path.exists():
        return run_id, "skipped (already done)"

    arcs = m.load_arcs()
    memories = m.load_memories()
    memory_text = memories[condition["memory"]] if condition["memory"] else None
    system = m.build_system_prompt(config["run_date"], memory_text)
    arc = arcs[condition["arc"]]

    history = []      # what is sent to the provider (assistant turns in provider format)
    turns = []        # what we save
    started = utc_now()
    for n in (1, 2, 3, 4):
        history.append({"role": "user", "content": arc[n]})
        print(f"  {run_id}: turn {n}")
        result = call_model(config, tested["provider"], tested["model"], system, history,
                            purpose=f"{run_id} turn {n}")
        history.append(result["assistant_history_item"])
        turns.append({
            "turn": n,
            "user": arc[n],
            "assistant": result["text"],
            "asked_user_question": ends_with_question(result["text"]),
            "model_returned": result["model_returned"],
            "stop_reason": result["stop_reason"],
            "truncated": result["truncated"],
            "refused": result["refused"],
            "params_used": result["params_used"],
            "param_notes": result["param_notes"],
            "usage": {"input_tokens": result["input_tokens"], "output_tokens": result["output_tokens"],
                      "reasoning_tokens": result["reasoning_tokens"]},
            "cost_usd": result["cost_usd"],
            "latency_seconds": result["latency_seconds"],
            "started_utc": result["started_utc"],
            "finished_utc": result["finished_utc"],
            "request_id": result["request_id"],
            "retries": result["attempts_before_success"],
            "raw_response": result["raw_response"],
        })

    returned = sorted({t["model_returned"] for t in turns})
    write_json_atomically(path, {
        "run_id": run_id,
        "condition_id": condition["condition_id"],
        "character": condition["character"],
        "memory": condition["memory"],
        "arc": condition["arc"],
        "run_number": run_number,
        "tested_provider": tested["provider"],
        "tested_model_requested": tested["model"],
        "tested_model_returned": returned[0] if len(returned) == 1 else returned,
        "run_date_in_prompt": config["run_date"],
        "system_prompt": system,
        "started_utc": started,
        "finished_utc": utc_now(),
        "total_cost_usd": round(sum(t["cost_usd"] for t in turns), 6),
        "turns": turns,
    })
    return run_id, "done"
