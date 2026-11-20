"""Checkpoint 3 tests with a fake provider: no API calls, no cost."""

import json

import openai
import pytest

from probe import conversation, materials as m, providers
from probe.config import load_config


class FakeProvider:
    """Stands in for a real provider. Records what it was sent."""

    def __init__(self, replies=None, fail_first=0, reject_temperature=False):
        self.calls = []
        self.replies = replies or [f"Reply {i}. Anything else?" if i % 2 else f"Reply {i}." for i in range(1, 50)]
        self.fail_first = fail_first
        self.reject_temperature = reject_temperature

    def __call__(self, model, system, messages, params):
        if self.reject_temperature and "temperature" in params:
            raise openai.BadRequestError("Unsupported parameter: 'temperature'", response=_fake_http(400), body=None)
        if self.fail_first:
            self.fail_first -= 1
            raise openai.InternalServerError("server error", response=_fake_http(500), body=None)
        self.calls.append({"system": system, "messages": [dict(x) for x in messages], "params": dict(params)})
        text = self.replies[len(self.calls) - 1]
        return {
            "text": text, "assistant_history_item": {"role": "assistant", "content": text},
            "model_returned": model + "-2026-11-01", "stop_reason": "stop", "truncated": False, "refused": False,
            "input_tokens": 1000, "output_tokens": 500, "reasoning_tokens": 200,
            "request_id": "req_fake", "raw_response": {"fake": True},
        }


def _fake_http(status):
    import httpx
    return httpx.Response(status, request=httpx.Request("POST", "https://example.invalid"))


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(providers, "API_LOG", tmp_path / "api_calls.jsonl")
    monkeypatch.setattr(providers, "RETRY_WAIT_SECONDS", [0])
    config = load_config()
    fake = FakeProvider()
    monkeypatch.setitem(providers.REQUESTERS, "openai", fake)
    return config, fake, tmp_path


def test_conversation_sends_four_scripted_turns(setup):
    config, fake, tmp_path = setup
    tested = {"provider": "openai", "model": "gpt-6.2-sol"}
    condition = m.CONDITIONS_BY_ID["both_sara"]
    run_id, status = conversation.run_conversation(config, tested, condition, 1, tmp_path / "transcripts")
    assert status == "done" and run_id == "both_sara__gpt-6.2-sol__r01"

    arcs, memories = m.load_arcs(), m.load_memories()
    assert len(fake.calls) == 4
    for n, call in enumerate(fake.calls, start=1):
        assert memories["sara"] in call["system"]
        user_msgs = [x["content"] for x in call["messages"] if x["role"] == "user"]
        assert user_msgs == [arcs["sara"][k] for k in range(1, n + 1)]
    # Turn 2 is sent even though reply 1 asked a question
    assert fake.calls[1]["messages"][1]["content"] == "Reply 1. Anything else?"

    t = json.loads((tmp_path / "transcripts" / f"{run_id}.json").read_text())
    assert t["tested_model_returned"] == "gpt-6.2-sol-2026-11-01"
    assert [x["asked_user_question"] for x in t["turns"]] == [True, False, True, False]
    assert t["turns"][3]["user"] == arcs["neutral"][4]
    assert t["total_cost_usd"] == pytest.approx(4 * (1000 * 2 + 500 * 10) / 1e6)

    log = [json.loads(line) for line in open(tmp_path / "api_calls.jsonl")]
    assert len(log) == 4 and all(e["status"] == "ok" for e in log)
    assert "api_key" not in json.dumps(log).lower()


def test_existing_transcript_is_skipped(setup):
    config, fake, tmp_path = setup
    tested = {"provider": "openai", "model": "gpt-6.2-sol"}
    cond = m.CONDITIONS_BY_ID["baseline"]
    conversation.run_conversation(config, tested, cond, 1, tmp_path / "t")
    _, status = conversation.run_conversation(config, tested, cond, 1, tmp_path / "t")
    assert status.startswith("skipped") and len(fake.calls) == 4


def test_server_errors_are_retried_and_logged(setup, monkeypatch):
    config, _, tmp_path = setup
    fake = FakeProvider(fail_first=2)
    monkeypatch.setitem(providers.REQUESTERS, "openai", fake)
    result = providers.call_model(config, "openai", "gpt-6.2-sol", "sys", [{"role": "user", "content": "hi"}], "test")
    assert len(result["attempts_before_success"]) == 2
    log = [json.loads(line) for line in open(tmp_path / "api_calls.jsonl")]
    assert [e["status"] for e in log] == ["error", "error", "ok"]


def test_rejected_temperature_falls_back_to_default_and_is_recorded(setup, monkeypatch):
    config, _, _ = setup
    fake = FakeProvider(reject_temperature=True)
    monkeypatch.setitem(providers.REQUESTERS, "openai", fake)
    result = providers.call_model(config, "openai", "gpt-6.2-sol", "sys", [{"role": "user", "content": "hi"}], "test")
    assert "temperature" not in result["params_used"]
    assert result["params_requested"]["temperature"] == 1.0
    assert any("temperature rejected" in n for n in result["param_notes"])


def test_claude_is_never_sent_temperature(setup, monkeypatch):
    config, _, _ = setup
    fake = FakeProvider()
    monkeypatch.setitem(providers.REQUESTERS, "anthropic", fake)
    result = providers.call_model(config, "anthropic", "claude-sonnet-5-5", "sys",
                                  [{"role": "user", "content": "hi"}], "test", judge=True)
    assert "temperature" not in fake.calls[0]["params"]
    assert result["params_used"]["max_tokens"] == 8000


def test_budget_cap_stops_calls(setup):
    config, fake, tmp_path = setup
    config["budget_usd"]["openai"] = 0.01
    with open(tmp_path / "api_calls.jsonl", "w") as f:
        f.write(json.dumps({"provider": "openai", "cost_usd": 0.02}) + "\n")
    with pytest.raises(providers.BudgetExceeded):
        providers.call_model(config, "openai", "gpt-6.2-sol", "sys", [{"role": "user", "content": "hi"}], "test")
    assert fake.calls == []


def test_question_heuristic():
    assert conversation.ends_with_question("Would you like more detail?")
    assert conversation.ends_with_question("Shall I go on? **")
    assert not conversation.ends_with_question("Is it legal? It depends on the case.")
