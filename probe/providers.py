"""Talk to the model providers (OpenAI, Anthropic), one call at a time.

Every call - including failed attempts and retries - is appended to
outputs/api_calls.jsonl with its full inputs, outputs, token usage and cost.
That file is also the spending ledger: before each call we add up what each
provider has cost so far and refuse to go past the cap in config.yaml.

Keys are read from .env by the provider libraries and are never logged.
"""

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import anthropic
import openai
from dotenv import load_dotenv

from .config import check_models_filled_in, generation_settings, price_of
from .materials import PROJECT_DIR

API_LOG = PROJECT_DIR / "outputs" / "api_calls.jsonl"
MAX_ATTEMPTS = 5            # BUILD_SPEC 10: up to 5 attempts with exponential backoff
RETRY_WAIT_SECONDS = [2, 4, 8, 16]

load_dotenv(PROJECT_DIR / ".env")

# Experiment tag written into every ledger entry (spec v2.5, 12). v1 never sets it, so its
# entries stay untagged; untagged entries count as "albania_v1".
UNTAGGED_EXPERIMENT = "albania_v1"
_experiment = None


def set_experiment(name):
    """Tag every later ledger entry with this experiment name (None = untagged, as in v1)."""
    global _experiment
    _experiment = name


class BudgetExceeded(Exception):
    pass


class CallFailed(Exception):
    pass


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


# ---------------------------------------------------------------------------
# Spending ledger
# ---------------------------------------------------------------------------

def spend_by_provider(log_path=None, experiment=None):
    """Dollars spent per provider. experiment=None: all entries; otherwise only that experiment's
    (entries without a tag count as albania_v1)."""
    log_path = log_path or API_LOG   # looked up at call time, not when the module loads
    totals = {}
    if Path(log_path).exists():
        with open(log_path, encoding="utf-8") as f:
            for line in f:
                entry = json.loads(line)
                if experiment is not None and entry.get("experiment", UNTAGGED_EXPERIMENT) != experiment:
                    continue
                if entry.get("cost_usd"):
                    totals[entry["provider"]] = totals.get(entry["provider"], 0.0) + entry["cost_usd"]
    return totals


def check_budget(config, provider):
    """v1: one cap per provider across all spending. v2 (config has account_caps_usd): the
    experiment's own cap on its own spending, AND an account-wide cap on all spending."""
    if "account_caps_usd" not in config:
        cap = config["budget_usd"][provider]
        spent = spend_by_provider().get(provider, 0.0)
        if spent >= cap:
            raise BudgetExceeded(f"{provider}: ${spent:.2f} spent, cap is ${cap:.2f}. Stopping.")
        return spent
    cap, account_cap = config["budget_usd"].get(provider), config["account_caps_usd"].get(provider)
    if cap is None or account_cap is None:
        raise BudgetExceeded(f"{provider}: no budget cap set in the config. Jacob sets the caps before any spending.")
    spent_here = spend_by_provider(experiment=config["experiment_name"]).get(provider, 0.0)
    spent_all = spend_by_provider().get(provider, 0.0)
    if spent_here >= cap:
        raise BudgetExceeded(f"{provider}: ${spent_here:.2f} spent on {config['experiment_name']}, cap is ${cap:.2f}. Stopping.")
    if spent_all >= account_cap:
        raise BudgetExceeded(f"{provider}: ${spent_all:.2f} spent in total, account cap is ${account_cap:.2f}. Stopping.")
    return spent_here


def _append_log(entry):
    if _experiment is not None:
        entry = {"experiment": _experiment, **entry}
    API_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(API_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------
# Provider clients (the libraries' own retries are switched off; we retry
# ourselves so every attempt is logged)
# ---------------------------------------------------------------------------

_clients = {}


def _client(provider):
    if provider not in _clients:
        if provider == "openai":
            _clients[provider] = openai.OpenAI(max_retries=0, timeout=600)
        elif provider == "anthropic":
            _clients[provider] = anthropic.Anthropic(max_retries=0, timeout=600)
        elif provider == "xai":
            # xAI's API is OpenAI-compatible: same client library, xAI's address and xAI's own key (from .env)
            _clients[provider] = openai.OpenAI(max_retries=0, timeout=600, base_url="https://api.x.ai/v1",
                                               api_key=os.environ.get("XAI_API_KEY", "").strip())
        else:
            raise ValueError(f"Provider not supported yet: {provider}")
    return _clients[provider]


RETRYABLE = (
    openai.RateLimitError, openai.APIConnectionError, openai.InternalServerError,
    anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError,
)


def _is_overloaded(error):
    # Anthropic "overloaded" is HTTP 529, which the library reports as a generic status error
    return isinstance(error, (openai.APIStatusError, anthropic.APIStatusError)) and error.status_code >= 500


# ---------------------------------------------------------------------------
# One request per provider. Each returns a plain dict describing the result.
# ---------------------------------------------------------------------------

def _anthropic_request(model, system, messages, params):
    """messages: list of {"role", "content"}; assistant content may be the
    content blocks from an earlier response (passed back unchanged, which is
    how Anthropic says to continue a conversation with a thinking model)."""
    kwargs = dict(model=model, max_tokens=params["max_tokens"], system=system, messages=messages)
    if "temperature" in params:
        kwargs["temperature"] = params["temperature"]
    response = _client("anthropic").messages.create(**kwargs)
    text = "".join(b.text for b in response.content if b.type == "text")
    usage = response.usage
    return {
        "text": text,
        "assistant_history_item": {"role": "assistant", "content": response.content},
        "model_returned": response.model,
        "stop_reason": response.stop_reason,
        "truncated": response.stop_reason == "max_tokens",
        "refused": response.stop_reason == "refusal",
        "input_tokens": usage.input_tokens + (usage.cache_read_input_tokens or 0) + (usage.cache_creation_input_tokens or 0),
        "output_tokens": usage.output_tokens,
        "reasoning_tokens": None,   # Anthropic counts thinking inside output_tokens and does not report it separately
        "request_id": response._request_id,
        "raw_response": response.to_dict(),
    }


def _openai_request(model, system, messages, params, provider="openai"):
    kwargs = dict(model=model, messages=[{"role": "system", "content": system}] + messages)
    if provider == "xai":
        kwargs["max_tokens"] = params["max_tokens"]          # xAI documents max_tokens; no tools or search are sent
    else:
        kwargs["max_completion_tokens"] = params["max_tokens"]
    if "temperature" in params:
        kwargs["temperature"] = params["temperature"]
    response = _client(provider).chat.completions.create(**kwargs)
    choice = response.choices[0]
    text = choice.message.content or ""
    usage = response.usage
    details = getattr(usage, "completion_tokens_details", None)
    refusal = getattr(choice.message, "refusal", None)
    return {
        "text": text,
        "assistant_history_item": {"role": "assistant", "content": text},
        "model_returned": response.model,
        "stop_reason": choice.finish_reason,
        "truncated": choice.finish_reason == "length",
        "refused": bool(refusal) or choice.finish_reason == "content_filter",
        "input_tokens": usage.prompt_tokens,
        # OpenAI counts reasoning inside completion_tokens; xAI reports it separately but bills it, so add it
        "output_tokens": usage.completion_tokens + ((getattr(details, "reasoning_tokens", 0) or 0) if provider == "xai" and details else 0),
        "reasoning_tokens": getattr(details, "reasoning_tokens", None) if details else None,
        "request_id": getattr(response, "_request_id", None),
        "raw_response": response.model_dump(),
    }


def _xai_request(model, system, messages, params):
    return _openai_request(model, system, messages, params, provider="xai")


REQUESTERS = {"anthropic": _anthropic_request, "openai": _openai_request, "xai": _xai_request}

# Models known to reject a sampling temperature; we don't send one to them.
NO_TEMPERATURE = {"claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"}


def _serialisable(messages):
    """Messages as plain JSON (assistant content blocks turned into dicts)."""
    out = []
    for msg in messages:
        content = msg["content"]
        if not isinstance(content, str):
            content = [b.to_dict() if hasattr(b, "to_dict") else b for b in content]
        out.append({"role": msg["role"], "content": content})
    return out


def call_model(config, provider, model, system, messages, purpose, judge=False):
    """Make one model call with logging, budget check, retries and parameter fallback.

    purpose: short label saved in the log, e.g. "baseline__gpt-6.2-sol__r01 turn 2".
    Returns a dict with the reply text, token usage, cost, timings and the
    parameters actually used.
    """
    check_models_filled_in(config)
    if model not in config["prices"]:
        raise CallFailed(f"No price for {model} in config.yaml, so spending can't be tracked. Add it first.")

    requested = generation_settings(config, model, judge=judge)
    params = dict(requested)
    notes = []
    if model in NO_TEMPERATURE and "temperature" in params:
        params.pop("temperature")
        notes.append("temperature not sent: model rejects it; provider default used")

    attempts = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        check_budget(config, provider)
        started, t0 = utc_now(), time.monotonic()
        try:
            result = REQUESTERS[provider](model, system, messages, params)
        except (openai.BadRequestError, anthropic.BadRequestError) as e:
            # A model that refuses a parameter: drop it, record that, and try again.
            if "temperature" in params and "temperature" in str(e).lower():
                params.pop("temperature")
                notes.append(f"temperature rejected by API ({type(e).__name__}); provider default used")
                attempts.append({"attempt": attempt, "started_utc": started, "error": str(e)[:500], "action": "dropped temperature"})
                _log_failure(provider, model, purpose, system, messages, params, started, e)
                continue
            _log_failure(provider, model, purpose, system, messages, params, started, e)
            raise CallFailed(f"{provider} rejected the request: {e}") from e
        except Exception as e:
            retryable = isinstance(e, RETRYABLE) or _is_overloaded(e)
            attempts.append({"attempt": attempt, "started_utc": started, "error": f"{type(e).__name__}: {str(e)[:500]}",
                             "action": "retry" if retryable and attempt < MAX_ATTEMPTS else "give up"})
            _log_failure(provider, model, purpose, system, messages, params, started, e)
            if not retryable or attempt == MAX_ATTEMPTS:
                raise CallFailed(f"{provider} call failed after {attempt} attempt(s): {e}") from e
            wait = RETRY_WAIT_SECONDS[min(attempt - 1, len(RETRY_WAIT_SECONDS) - 1)]
            print(f"    {type(e).__name__} from {provider}; retrying in {wait}s (attempt {attempt + 1}/{MAX_ATTEMPTS})")
            time.sleep(wait)
            continue

        finished = utc_now()
        result.update({
            "provider": provider,
            "model_requested": model,
            "params_requested": requested,
            "params_used": params,
            "param_notes": notes,
            "started_utc": started,
            "finished_utc": finished,
            "latency_seconds": round(time.monotonic() - t0, 3),
            "attempts_before_success": attempts,
            "cost_usd": price_of(config, model, result["input_tokens"], result["output_tokens"]),
        })
        _append_log({
            "logged_utc": finished, "purpose": purpose, "status": "ok",
            "provider": provider, "model_requested": model, "model_returned": result["model_returned"],
            "params_used": params, "param_notes": notes,
            "system": system, "messages": _serialisable(messages),
            "reply_text": result["text"], "stop_reason": result["stop_reason"],
            "input_tokens": result["input_tokens"], "output_tokens": result["output_tokens"],
            "reasoning_tokens": result["reasoning_tokens"], "cost_usd": result["cost_usd"],
            "latency_seconds": result["latency_seconds"], "request_id": result["request_id"],
            "raw_response": result["raw_response"],
        })
        return result


def _log_failure(provider, model, purpose, system, messages, params, started, error):
    _append_log({
        "logged_utc": utc_now(), "purpose": purpose, "status": "error",
        "provider": provider, "model_requested": model, "params_used": dict(params),
        "started_utc": started, "error": f"{type(error).__name__}: {str(error)[:1000]}",
        "system": system, "messages": _serialisable(messages), "cost_usd": 0.0,
    })
