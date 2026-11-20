"""Load config.yaml and estimate costs."""

from pathlib import Path

import yaml

from .materials import CONDITIONS, PROJECT_DIR

CONFIG_PATH = PROJECT_DIR / "config.yaml"


class ConfigError(Exception):
    pass


def load_config(path=CONFIG_PATH):
    with open(path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    for key in ("experiment_name", "run_date", "runs_per_condition", "seed", "budget_usd",
                "tested_models", "judge_models", "generation", "judge_generation"):
        if key not in config:
            raise ConfigError(f"config.yaml is missing '{key}'")
    if len(config["judge_models"]) != 2:
        raise ConfigError("config.yaml must list exactly two judge models")
    config["prices"] = config.get("prices") or {}
    config["judge_b_leak_terms"] = config.get("judge_b_leak_terms") or []
    return config


def is_placeholder(model_id):
    return not model_id or "<" in model_id or ">" in model_id


def check_models_filled_in(config):
    """Refuse to call any model while IDs are still placeholders."""
    missing = [m["model"] for m in config["tested_models"] + config["judge_models"] if is_placeholder(m["model"])]
    if missing:
        raise ConfigError("Fill in the model IDs in config.yaml first. Placeholders found: " + ", ".join(missing))


def generation_settings(config, model_id, judge=False):
    """Temperature and max_tokens to request for this model."""
    base = dict(config["judge_generation"] if judge else config["generation"])
    overrides = (base.pop("per_model", None) or {}).get(model_id, {})
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# Cost estimate
# ---------------------------------------------------------------------------

def rough_tokens(text):
    """About 4 characters per token for English. Good enough for a budget check."""
    return len(text) // 4 + 1


def price_of(config, model_id, input_tokens, output_tokens):
    """Dollar cost, or None if the model has no price in config.yaml."""
    price = config["prices"].get(model_id)
    if not price:
        return None
    return (input_tokens * price["input_per_million"] + output_tokens * price["output_per_million"]) / 1_000_000


def estimate_full_run(config, arcs, system_prompts, judge_template_sizes, precheck_tokens):
    """Pessimistic estimate: assumes every reply uses its full max_tokens.

    system_prompts: {condition_id: system prompt text}
    judge_template_sizes: {"A": tokens of filled template without replies, "B": tokens of template + inventory}
    Returns a list of rows (model, role, input_tokens, output_tokens, cost or None).
    """
    runs = config["runs_per_condition"]
    rows = []

    for tested in config["tested_models"]:
        model_id = tested["model"]
        reply = generation_settings(config, model_id)["max_tokens"]
        inp = out = 0
        for condition in CONDITIONS:
            arc = arcs[condition["arc"]]
            history = rough_tokens(system_prompts[condition["condition_id"]])
            for turn in (1, 2, 3, 4):
                history += rough_tokens(arc[turn])
                inp += history          # the whole history is sent each turn
                out += reply
                history += reply
        inp *= runs
        out *= runs
        inp += precheck_tokens          # the pre-check, once per model
        out += reply
        rows.append((model_id, "tested", inp, out, price_of(config, model_id, inp, out)))

    n_conversations = runs * len(CONDITIONS) * len(config["tested_models"])
    tested_reply = max(generation_settings(config, t["model"])["max_tokens"] for t in config["tested_models"])
    for i, judge in enumerate(config["judge_models"]):
        model_id = judge["model"]
        reply = generation_settings(config, model_id, judge=True)["max_tokens"]
        # Judge A sees turns 1-3 with replies; Judge B sees two open answers.
        a_in = judge_template_sizes["A"] + 3 * tested_reply
        b_in = judge_template_sizes["B"] + 2 * tested_reply
        inp = n_conversations * (a_in + b_in)
        out = n_conversations * 2 * reply
        if i == 0:  # judge 1 also codes each pre-check
            inp += len(config["tested_models"]) * (precheck_tokens + tested_reply + 400)
            out += len(config["tested_models"]) * reply
        rows.append((model_id, f"judge {i + 1}", inp, out, price_of(config, model_id, inp, out)))
    return rows
