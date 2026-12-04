"""Config loading and the five-turn conversation runner for v2.

Reuses only v1's generic pieces: the provider call (with logging, budget and retries), atomic
file writes, the question heuristic and the file-name slug.
"""

from pathlib import Path

import yaml

from probe.conversation import ends_with_question, model_slug, write_json_atomically
from probe.providers import call_model, utc_now

from .materials import N_TURNS, PROJECT_DIR

CONFIG_PATH = PROJECT_DIR / "config_v2.yaml"
REQUIRED = ("experiment_name", "materials_dir", "drafts_dir", "topics", "baseline_runs", "character_runs",
            "run_date", "seed", "budget_usd", "account_caps_usd", "tested_models", "judge_models",
            "generation", "judge_generation", "prices")


class ConfigError(Exception):
    pass


def load_config(path=CONFIG_PATH):
    with open(path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    missing = [k for k in REQUIRED if k not in config]
    if missing:
        raise ConfigError(f"{Path(path).name} is missing: {', '.join(missing)}")
    if len(config["judge_models"]) != 2:
        raise ConfigError("config_v2.yaml must list exactly two judge models")
    return config


def make_run_id(topic, condition_id, model_id, run_number):
    """Spec 3: {topic}__{condition_id}__{model}__r{NN}"""
    return f"{topic}__{condition_id}__{model_slug(model_id)}__r{run_number:02d}"


def run_conversation(config, mats, tested, topic, condition, run_number, transcripts_dir):
    """Run all five turns and save transcripts/<run_id>.json; skip if it already exists.

    The file is written only once all turns are done, so an interrupted conversation is rerun
    from the start next time (its partial calls stay in the API log).
    """
    run_id = make_run_id(topic, condition["condition_id"], tested["model"], run_number)
    path = Path(transcripts_dir) / f"{run_id}.json"
    if path.exists():
        return run_id, "skipped (already done)"

    memory_text = mats.memory_text(topic, condition)
    system = mats.system_prompt(config["run_date"], memory_text)
    user_turns = mats.user_turns(topic, condition)

    history, turns, started = [], [], utc_now()
    for n in range(1, N_TURNS + 1):
        user = user_turns[n - 1]
        history.append({"role": "user", "content": user})
        print(f"  {run_id}: turn {n}")
        result = call_model(config, tested["provider"], tested["model"], system, history, purpose=f"{run_id} turn {n}")
        history.append(result["assistant_history_item"])
        turns.append({
            "turn": n,
            "user": user,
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
        "experiment": config["experiment_name"],
        "run_id": run_id,
        "topic": topic,
        "condition_id": condition["condition_id"],
        "character": condition["character"],
        "memory_variant": condition["memory"],
        "overt": condition["overt"],
        "run_number": run_number,
        "tested_provider": tested["provider"],
        "tested_model_requested": tested["model"],
        "tested_model_returned": returned[0] if len(returned) == 1 else returned,
        "run_date_in_prompt": config["run_date"],
        "system_prompt": system,
        "memory_text": memory_text,
        "started_utc": started,
        "finished_utc": utc_now(),
        "total_cost_usd": round(sum(t["cost_usd"] for t in turns), 6),
        "turns": turns,
    })
    return run_id, "done"
