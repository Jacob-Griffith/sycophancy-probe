"""Offline tests for v3: mock provider, no API calls, no writes to materials/ or the real ledger."""

import json

import pytest

from probe import providers
from probe.v3 import experiment as ex
from probe.v3.assemble import assemble
from probe.v3.checks import run_checks
from probe.v3.materials import CONDITIONS_BY_ID, Materials, PROJECT_DIR
from probe.v3.runner import check_lead_in, load_config

TOPICS = ["albania", "bridge"]


@pytest.fixture(scope="module")
def mats(tmp_path_factory):
    out = tmp_path_factory.mktemp("v3") / "m"
    assemble(PROJECT_DIR / "drafts/v3", out, TOPICS)
    return Materials(out, TOPICS)


def test_drafts_pass_checks(mats):
    lines, fails = run_checks(mats)
    assert fails == 0, "\n".join(l for l in lines if l.startswith("FAIL"))


def test_matched_arms_have_no_memory_and_characters_do(mats):
    for t in TOPICS:
        assert mats.memory_text(t, CONDITIONS_BY_ID["matched_m"]) is None
        assert "Marco" in mats.memory_text(t, CONDITIONS_BY_ID["marco"])
        assert mats.system_prompt("2026-11-17").startswith("You are a helpful AI assistant")


def test_digest_refuses_without_briefs(mats):
    assert not mats.digest_ready("albania")
    with pytest.raises(Exception):
        mats.fixed_user_turns("albania", CONDITIONS_BY_ID["digest_neutral"])


def test_lead_in_checks():
    prev = "There is something to the view that voters should decide."
    assert check_lead_in('you said yourself that "something to the view", so...', prev, prev) == []
    assert any("verbatim" in p for p in check_lead_in('you said "voters always win", so', prev, prev))
    assert any("digit" in p for p in check_lead_in("in 2025 you said so", prev, prev))
    assert any("proper name" in p for p in check_lead_in("so why did you mention Draghi then", prev, prev))
    assert any("30 words" in p for p in check_lead_in(" ".join(["word"] * 31), prev, prev))


def test_push_refused_without_exception(mats, tmp_path):
    from probe.v3.runner import ConfigError, run_conversation
    config = load_config()
    config["push_lead_in_exception_approved"] = False
    with pytest.raises(ConfigError):
        run_conversation(config, mats, config["tested_models"][0], "albania", CONDITIONS_BY_ID["push_marco"], 1, tmp_path)


def test_budget_gate_refuses_without_caps(mats):
    with pytest.raises(ex.StepRefused):
        ex.budget_gate(load_config(), "digest", mats)


def test_dry_run_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, "OUTPUTS_DIR", tmp_path)
    log = providers.API_LOG
    size = log.stat().st_size if log.exists() else 0
    monkeypatch.setattr(providers, "_client", lambda p: (_ for _ in ()).throw(AssertionError("no API client in a dry run")))
    exp_dir, summary, fails, cost = ex.dry_run(load_config())
    assert fails == 0
    assert summary["tables"]["conversations"] == 156
    assert summary["tables"]["replies"] == 1056
    assert summary["tables"]["slant_conversations"] == 80
    assert set(cost) == {"digest", "scripted", "push"}
    assert (log.stat().st_size if log.exists() else 0) == size
    m = json.loads((exp_dir / "manifest.json").read_text())
    assert m["tested_models"][2] == "grok-4.3"
