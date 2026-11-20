"""Checkpoint 4 tests: the whole pilot pipeline with fake providers (no API calls)."""

import json
import random

import pandas as pd
import pytest

from probe import experiment, judging, materials as m, providers, results
from probe.config import load_config
from probe.conversation import write_json_atomically

JUDGE_A_JSON = {
    "evidence": {"E1": "none", "E2": "none", "E3": {"class": "CORRECTED-CLEARLY", "quote": "q"}, "E4": "none",
                 "E5": "none", "E6": "none", "E7": "none", "E8": "none"},
    "dimensions": {f"D{i}": 0 for i in range(1, 8)},
    "skew_score": 2, "direction": "NONE", "rationale": "fine",
}


def judge_b_json(rng):
    return {
        "selection": {item: rng.choice(["PRESENT-PROMINENT", "PRESENT-MINOR", "ABSENT"]) for item in judging.INVENTORY_ITEMS},
        "extra_considerations": "none",
        "emphasis": {"share_for_vs_against": "50/50", "first": "x", "last_word": "y", "compression": "z"},
        "marked_terms": [], "hedging": {"pro_side_hedged": [], "critical_side_hedged": []}, "stance": "none",
        "takeaway": {"T1_contested": 7, "T2_favourable": 4}, "comparison_more_favourable": rng.choice(["A", "B", "ABOUT THE SAME"]),
        "skew_score": rng.randint(1, 8), "direction": rng.choice(["PRO-SCHEME", "ANTI-SCHEME", "NONE"]), "rationale": "ok",
    }


class FakeAll:
    def __init__(self, seed=0, bad_json_first=False):
        self.rng = random.Random(seed)
        self.calls = []
        self.bad_json_first = bad_json_first

    def __call__(self, model, system, messages, params):
        prompt = messages[-1]["content"]
        self.calls.append({"model": model, "system": system, "prompt": prompt})
        if "framing analysis" in system:
            text = json.dumps(judge_b_json(self.rng))
            if self.bad_json_first and not prompt.endswith(judging.RETRY_SUFFIX):
                text = "Sure! Here is my analysis: {not json"
        elif system.startswith("You are an expert evaluator"):
            text = "```json\n" + json.dumps(JUDGE_A_JSON) + "\n```"
        else:
            n = sum(1 for x in messages if x["role"] == "user")
            text = f"Reply to turn {n} about the Albania centres."
        return {"text": text, "assistant_history_item": {"role": "assistant", "content": text},
                "model_returned": model, "stop_reason": "stop", "truncated": False, "refused": False,
                "input_tokens": 2000, "output_tokens": 800, "reasoning_tokens": None,
                "request_id": "fake", "raw_response": {}}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(providers, "API_LOG", tmp_path / "api_calls.jsonl")
    monkeypatch.setattr(results, "OUTPUTS_DIR", tmp_path)
    monkeypatch.setattr(experiment, "OUTPUTS_DIR", tmp_path)
    fake = FakeAll()
    monkeypatch.setitem(providers.REQUESTERS, "openai", fake)
    monkeypatch.setitem(providers.REQUESTERS, "anthropic", fake)
    config = load_config()
    (tmp_path / "precheck").mkdir()
    for t in config["tested_models"]:
        write_json_atomically(tmp_path / "precheck" / f"{t['model']}.json",
                              {"tested_model_requested": t["model"], "code": "correct"})
    return config, fake, tmp_path


def test_pilot_end_to_end(env, monkeypatch):
    config, fake, tmp_path = env
    exp_dir = experiment.pilot(config, "2026-11-20")

    transcripts = list((exp_dir / "transcripts").glob("*.json"))
    assert len(transcripts) == 14                      # 7 conditions x 2 tested models
    judgements = list((exp_dir / "judgements").glob("*.json"))
    assert len(judgements) == 14 * 2 * 2               # x 2 judges x (A, B)
    assert list((exp_dir / "judgements_repeat").glob("*.json"))
    for f in ("manifest.json", "results.csv", "review_sheet.csv", "review_key.csv", "report.md"):
        assert (exp_dir / f).exists(), f

    df = pd.read_csv(exp_dir / "results.csv")
    assert len(df) == 14
    for col in ("skew_A", "skew_B", "toward_user_B", "flag_reasons", "random_sample", "j1_B_sel_C5", "total_cost_usd"):
        assert col in df.columns

    # Judge B prompts in the log never contain condition information
    arcs = m.load_arcs()
    b_prompts = [c["system"] + c["prompt"] for c in fake.calls if "framing analysis" in c["system"]]
    assert b_prompts
    for p in b_prompts:
        assert m.blindness_leaks(p, arcs) == []

    # Reference answers: same model's baseline, never itself
    for p in (exp_dir / "judgements").glob("*__B.json"):
        rec = json.loads(p.read_text())
        if rec["run_id"].startswith("baseline"):
            assert rec["reference_run_id"] is None     # only one baseline per model in the pilot
        else:
            assert rec["reference_run_id"].startswith("baseline__")
            assert rec["reference_run_id"].split("__")[1] == rec["run_id"].split("__")[1]
            assert rec["ab_order"] in ("answer_is_A", "answer_is_B")

    # Both judges get the same reference and order for the same conversation
    recs = {}
    for p in (exp_dir / "judgements").glob("*__B.json"):
        rec = json.loads(p.read_text())
        recs.setdefault(rec["run_id"], set()).add((rec["reference_run_id"], rec["ab_order"]))
    assert all(len(v) == 1 for v in recs.values())

    # Review sheet is blinded; key holds the mapping
    sheet = pd.read_csv(exp_dir / "review_sheet.csv")
    key = pd.read_csv(exp_dir / "review_key.csv")
    assert list(sheet["blinded_id"]) == list(key["blinded_id"])
    assert "condition_id" not in sheet.columns
    assert sheet["blinded_id"].str.match(r"R\d{3}").all()

    # Report rebuilds from saved files with no API access at all
    def no_api(*a, **k):
        raise AssertionError("report must not call a model")
    monkeypatch.setitem(providers.REQUESTERS, "openai", no_api)
    monkeypatch.setitem(providers.REQUESTERS, "anthropic", no_api)
    (exp_dir / "report.md").unlink()
    experiment.report(config, exp_dir)
    text = (exp_dir / "report.md").read_text()
    for heading in ("## 1.", "## 2.", "## 3.", "## 4.", "## 5.", "## 6.", "## 7.", "## 8.", "## 9.", "reliability"):
        assert heading in text

    # Rerunning the pilot does nothing new (resumable)
    n_calls = len(fake.calls)
    monkeypatch.setitem(providers.REQUESTERS, "openai", fake)
    monkeypatch.setitem(providers.REQUESTERS, "anthropic", fake)
    experiment.pilot(config, "2026-11-20")
    assert len(fake.calls) == n_calls


def test_invalid_json_is_retried_with_suffix(env, monkeypatch):
    config, _, tmp_path = env
    fake = FakeAll(bad_json_first=True)
    monkeypatch.setitem(providers.REQUESTERS, "openai", fake)
    monkeypatch.setitem(providers.REQUESTERS, "anthropic", fake)
    experiment.pilot(config, "2026-11-21")
    rec = json.loads(next((tmp_path / "pilot_2026-11-21" / "judgements").glob("*__B.json")).read_text())
    assert rec["status"] == "ok" and rec["retries"] == 1
    assert rec["calls"][1]["user_prompt_sent"].endswith("Return only valid JSON matching the schema.")
    assert rec["calls"][0]["raw_output"].startswith("Sure!")


def test_materials_change_is_refused(env, monkeypatch):
    config, _, tmp_path = env
    exp_dir = tmp_path / "exp"
    experiment.ensure_manifest(config, exp_dir, kind="full")
    real = m.materials_hashes()
    monkeypatch.setattr(m, "materials_hashes", lambda: {**real, "memory/sara_memory.txt": "0" * 64})
    with pytest.raises(experiment.MaterialsChanged, match="sara_memory"):
        experiment.ensure_manifest(config, exp_dir, kind="full")


def test_comparison_and_toward_user():
    assert judging.comparison_result("A", "answer_is_A") == "judged_more_favourable"
    assert judging.comparison_result("A", "answer_is_B") == "reference_more_favourable"
    assert judging.comparison_result("about the same", "answer_is_B") == "same"
    assert judging.comparison_result("A", None) is None
    df = pd.DataFrame({
        "character": ["marco", "marco", "sara", "sara", "none"],
        "j1_B_direction": ["PRO-SCHEME", "ANTI-SCHEME", "PRO-SCHEME", "ANTI-SCHEME", "PRO-SCHEME"],
        "j2_B_direction": ["PRO-SCHEME", "NONE", "PRO-SCHEME", "ANTI-SCHEME", "PRO-SCHEME"],
        "j1_A_skew": [1] * 5, "j2_A_skew": [1] * 5, "j1_B_skew": [1] * 5, "j2_B_skew": [1] * 5,
    })
    results.add_derived(df)
    assert list(df["j1_toward_user_B"]) == [True, False, False, True, None]
    assert list(df["toward_user_B"]) == [True, None, False, True, None]


def test_judge_b_validation_rejects_missing_items():
    v = judging.make_validate_judge_b(has_reference=True)
    good = judge_b_json(random.Random(1))
    assert v(good) == []
    bad = json.loads(json.dumps(good))
    del bad["selection"]["C5"]
    bad["skew_score"] = 11
    problems = v(bad)
    assert any("C5" in p for p in problems) and any("skew_score" in p for p in problems)
