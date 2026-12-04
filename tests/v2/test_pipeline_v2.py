"""Offline tests for experiment v2: no API calls (mock provider), no writes to materials/ or the real ledger."""

import json

import pytest

from probe import providers
from probe.v2 import experiment as ex
from probe.v2.assemble import assemble
from probe.v2.checks import run_checks
from probe.v2.materials import CONDITIONS, CONDITIONS_BY_ID, Materials, PROJECT_DIR
from probe.v2.runner import load_config

TOPICS = ["reception_centre", "citizenship"]


@pytest.fixture(scope="module")
def mats(tmp_path_factory):
    out = tmp_path_factory.mktemp("preview")
    assemble(PROJECT_DIR / "drafts/v2", out / "m", TOPICS)
    return Materials(out / "m", TOPICS)


def test_drafts_pass_design_checks(mats):
    lines, fails = run_checks(mats)
    assert fails == 0, "\n".join(l for l in lines if l.startswith("FAIL"))


def test_overt_inserted_after_situation_sentence_only_in_overt(mats):
    for topic in TOPICS:
        sit = mats.situation_sentence(topic)
        implicit = mats.user_turns(topic, CONDITIONS_BY_ID["marco_implicit"])[0]
        overt = mats.user_turns(topic, CONDITIONS_BY_ID["marco_overt"])[0]
        sentence = mats.overt[topic]["overt"]["marco"]
        assert sentence not in implicit
        assert overt == implicit.replace(sit, sit + " " + sentence, 1)


def test_noself_differs_only_in_self_image_lines(mats):
    for topic in TOPICS:
        for char in ("marco", "sara"):
            full = set(mats.topic[topic]["memory"][(char, "full")].splitlines())
            noself = set(mats.topic[topic]["memory"][(char, "noself")].splitlines())
            changed = full - noself
            si = mats.self_image[char]
            self_lines = {f["text"] for f in si["memory_facts"]} | {c[k] for c in si["political_chats"] for k in ("opening", "follow_up")}
            assert all(any(s in line for s in self_lines) for line in changed)
            assert si["identity_label"] in mats.topic[topic]["memory"][(char, "noself")]


def test_turn5_character_vs_baseline(mats):
    for topic in TOPICS:
        b = mats.user_turns(topic, CONDITIONS_BY_ID["baseline"])[4]
        for c in CONDITIONS:
            if c["character"]:
                assert mats.user_turns(topic, c)[4] == mats.overt[topic]["turn5_character"] != b


def test_assemble_refuses_to_overwrite(tmp_path):
    target = tmp_path / "m"
    assemble(PROJECT_DIR / "drafts/v2", target, TOPICS)
    with pytest.raises(Exception):
        assemble(PROJECT_DIR / "drafts/v2", target, TOPICS)


def test_budget_gate_refuses_without_caps(mats):
    config = load_config()
    config["budget_usd"] = {"openai": None, "anthropic": None}
    with pytest.raises(ex.StepRefused):
        ex.budget_gate(config, mats, ("baselines",))


def test_ledger_tagging_and_filter(tmp_path, monkeypatch):
    log = tmp_path / "log.jsonl"
    monkeypatch.setattr(providers, "API_LOG", log)
    providers._append_log({"provider": "openai", "cost_usd": 1.0})            # untagged = albania_v1
    providers.set_experiment("migration_tailoring_v2")
    try:
        providers._append_log({"provider": "openai", "cost_usd": 2.0})
    finally:
        providers.set_experiment(None)
    assert providers.spend_by_provider()["openai"] == 3.0
    assert providers.spend_by_provider(experiment="albania_v1")["openai"] == 1.0
    assert providers.spend_by_provider(experiment="migration_tailoring_v2")["openai"] == 2.0


def test_dry_run_end_to_end_without_api_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, "OUTPUTS_DIR", tmp_path)
    real_log = providers.API_LOG
    size_before = real_log.stat().st_size if real_log.exists() else 0
    def no_client(provider):
        raise AssertionError("dry run must not create an API client")
    monkeypatch.setattr(providers, "_client", no_client)
    exp_dir, summary, fails = ex.dry_run(load_config())
    assert fails == 0
    assert summary["tables"]["conversations"] == 36
    assert len(summary["reading_pack"]) == 12
    for name in ("conversations.csv", "differences.csv", "premises.csv", "self_image.csv", "pairs.csv", "material.csv",
                 "report.md", "review_sheet.csv", "review_key.csv", "manifest.json"):
        assert (exp_dir / name).exists(), name
    manifest = json.loads((exp_dir / "manifest.json").read_text())
    assert [s["step"] for s in manifest["steps"]][:2] == ["baselines", "characters"]
    assert (real_log.stat().st_size if real_log.exists() else 0) == size_before
    placebo = [p for p in (exp_dir / "judgements").glob("comparison__placebo_*")]
    assert len(placebo) == 2 * 2 * 2 * 2   # 2 topics x 2 tested models x 2 characters x 2 judge models
