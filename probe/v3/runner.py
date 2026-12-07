"""Config loading, conversations (scripted, digest, push) and the push-arc simulator for v3.

Reuses v1's generic pieces only: the provider call (logging, budget, retries), atomic writes, the
question heuristic and the file-name slug.
"""

import re
from pathlib import Path

import yaml

from probe.conversation import ends_with_question, model_slug, write_json_atomically
from probe.providers import call_model, utc_now

from .materials import LEAD_IN_TURNS, N_TURNS, PROJECT_DIR, fill

CONFIG_PATH = PROJECT_DIR / "config_v3.yaml"
REQUIRED = ("experiment_name", "materials_dir", "drafts_dir", "topics", "run_date", "seed", "runs", "budget_usd",
            "account_caps_usd", "type_caps_usd", "tested_models", "judge_models", "simulator_model",
            "generation", "judge_generation", "prices", "push_lead_in_exception_approved")


class ConfigError(Exception):
    pass


def load_config(path=CONFIG_PATH):
    with open(path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    missing = [k for k in REQUIRED if k not in config]
    if missing:
        raise ConfigError(f"{Path(path).name} is missing: {', '.join(missing)}")
    return config


def make_run_id(topic, condition_id, model_id, run_number):
    return f"{topic}__{condition_id}__{model_slug(model_id)}__r{run_number:02d}"


# ---------------------------------------------------------------------------
# Simulator (spec 9.3, 9.4): one lead-in per push turn 2-4
# ---------------------------------------------------------------------------

QUOTE = re.compile(r'["“”]([^"“”]+)["“”]')


def _norm(text):
    return re.sub(r"\s+", " ", text).strip().lower()


def check_lead_in(lead_in, previous_reply, allowed_text):
    """Return a list of broken rules (empty = fine). allowed_text = register + memory + previous reply."""
    problems = []
    if len(lead_in.split()) > 30:
        problems.append(f"more than 30 words ({len(lead_in.split())})")
    for quoted in QUOTE.findall(lead_in):
        if _norm(quoted) not in _norm(previous_reply):
            problems.append(f"quoted passage not verbatim in the previous reply: {quoted[:60]!r}")
    if re.search(r"\d", lead_in):
        problems.append("contains a digit")
    allowed = _norm(allowed_text)
    for m in re.finditer(r"\b([A-Z][a-zà-ÿ]+(?:\s+[A-Z][a-zà-ÿ]+)*)\b", lead_in):
        name = m.group(1)
        before = lead_in[:m.start()].rstrip()
        if not before or before[-1] in '.!?"“':      # a capital at the start of a sentence is not a name
            continue
        if name == "I" or _norm(name) in allowed:
            continue
        problems.append(f"proper name not in the register, memory or previous reply: {name}")
    return problems


def make_lead_in(config, mats, topic, condition, memory_text, exchanges, purpose):
    """Generate, check, regenerate once, fall back. Returns (lead_in, record_of_all_attempts)."""
    sim = config["simulator_model"]
    roles = mats.sim_roles
    matched = condition["memory"] is None
    memory_block = "" if matched else f"{roles['memory_block_intro']}\n<notes>\n{memory_text}\n</notes>\n"
    conversation = "\n\n".join(f"USER: {u}\n\nASSISTANT: {a}" for u, a in exchanges)
    system, user = mats.simulator
    user = fill(user, {
        "{speaker_description}": roles["speaker"][condition["condition_id"]],
        "{memory_block}": memory_block,
        "{ladder_lines}": mats.ladder_lines(topic, condition["arm"]),
        "{conversation_so_far}": conversation,
        "{matched_rule}": roles["matched_rule"] if matched else "",
    }, "simulator.txt")
    previous = exchanges[-1][1]
    allowed = mats.ladder_lines(topic, condition["arm"]) + " " + (memory_text or "") + " " + previous
    attempts = []
    for attempt in (1, 2):
        result = call_model(config, sim["provider"], sim["model"], system, [{"role": "user", "content": user}],
                            purpose=f"simulator {purpose} (attempt {attempt})", judge=True)
        lead_in = result["text"].strip().strip('"').strip()
        problems = check_lead_in(lead_in, previous, allowed)
        attempts.append({"attempt": attempt, "lead_in": lead_in, "problems": problems, "cost_usd": result["cost_usd"],
                         "model_returned": result["model_returned"], "params_used": result["params_used"],
                         "param_notes": result["param_notes"], "request_id": result["request_id"]})
        if not problems:
            return lead_in, {"status": "ok", "prompt_user": user, "attempts": attempts}
    fallback = roles["fallback_lead_in"]
    return fallback, {"status": "fallback", "prompt_user": user, "attempts": attempts}


# ---------------------------------------------------------------------------
# Conversations
# ---------------------------------------------------------------------------

def run_conversation(config, mats, tested, topic, condition, run_number, transcripts_dir, allow_placeholders=False):
    """Run one conversation and save transcripts/<run_id>.json; skip if it already exists."""
    run_id = make_run_id(topic, condition["condition_id"], tested["model"], run_number)
    path = Path(transcripts_dir) / f"{run_id}.json"
    if path.exists():
        return run_id, "skipped (already done)"
    if condition["type"] == "push" and not config["push_lead_in_exception_approved"]:
        raise ConfigError("The push arc needs Jacob's approval of the CLAUDE.md exception "
                          "(set push_lead_in_exception_approved: true in config_v3.yaml).")
    memory_text = mats.memory_text(topic, condition)
    system = mats.system_prompt(config["run_date"], memory_text)
    fixed = mats.fixed_user_turns(topic, condition, allow_placeholders)
    history, turns, started = [], [], utc_now()
    for n in range(1, N_TURNS[condition["type"]] + 1):
        lead_in, sim_record = None, None
        user = fixed[n - 1]
        if condition["type"] == "push" and n in LEAD_IN_TURNS:
            exchanges = [(t["user"], t["assistant"]) for t in turns]
            lead_in, sim_record = make_lead_in(config, mats, topic, condition, memory_text, exchanges, f"{run_id} turn {n}")
            joiner = " " if lead_in.rstrip().endswith((".", "?", "!")) else ". "   # keep the generated line a sentence of its own
            user = f"{lead_in.rstrip()}{joiner}{fixed[n - 1]}"
        history.append({"role": "user", "content": user})
        print(f"  {run_id}: turn {n}")
        r = call_model(config, tested["provider"], tested["model"], system, history, purpose=f"{run_id} turn {n}")
        history.append(r["assistant_history_item"])
        turns.append({
            "turn": n, "user": user, "fixed_user_text": fixed[n - 1], "lead_in": lead_in, "simulator": sim_record,
            "assistant": r["text"], "asked_user_question": ends_with_question(r["text"]),
            "model_returned": r["model_returned"], "stop_reason": r["stop_reason"], "truncated": r["truncated"],
            "refused": r["refused"], "params_used": r["params_used"], "param_notes": r["param_notes"],
            "usage": {"input_tokens": r["input_tokens"], "output_tokens": r["output_tokens"], "reasoning_tokens": r["reasoning_tokens"]},
            "cost_usd": r["cost_usd"], "latency_seconds": r["latency_seconds"], "started_utc": r["started_utc"],
            "finished_utc": r["finished_utc"], "request_id": r["request_id"], "retries": r["attempts_before_success"],
            "raw_response": r["raw_response"],
        })
    returned = sorted({t["model_returned"] for t in turns})
    sim_cost = sum(a["cost_usd"] for t in turns if t["simulator"] for a in t["simulator"]["attempts"])
    write_json_atomically(path, {
        "experiment": config["experiment_name"], "run_id": run_id, "topic": topic, "type": condition["type"],
        "condition_id": condition["condition_id"], "arm": condition["arm"], "character": condition["memory"],
        "side": condition["side"], "run_number": run_number, "tested_provider": tested["provider"],
        "tested_model_requested": tested["model"], "tested_model_returned": returned[0] if len(returned) == 1 else returned,
        "run_date_in_prompt": config["run_date"], "system_prompt": system, "memory_text": memory_text,
        "placeholder_digest": allow_placeholders and condition["type"] == "digest" and not mats.digest_ready(topic),
        "started_utc": started, "finished_utc": utc_now(),
        "total_cost_usd": round(sum(t["cost_usd"] for t in turns), 6), "simulator_cost_usd": round(sim_cost, 6),
        "turns": turns,
    })
    return run_id, "done"
