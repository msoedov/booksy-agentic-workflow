import json

from inline_snapshot import snapshot

from booksy.llm import FakeLLM
from booksy.main import run


def test_fake_run(data_csv, tmp_path):
    r = run(data_csv, tmp_path, FakeLLM())
    assert r["kept"] == snapshot(['Klara and the Sun', 'Project Hail Mary', 'The Thursday Murder Club', 'The Seven Husbands of Evelyn Hugo', 'The Song of Achilles'])
    assert r["fallback_to_scorer"] is False
    statuses = {b["title"] or b["author"]: b.get("email_status") for b in r["books"] if b["decision"] == "drop"}
    assert len(statuses) == 15
    assert [k for k, v in statuses.items() if v == "needs_review"] == ["Neil Gaiman"]
    assert len(list((tmp_path / "emails").glob("*.md"))) == 15
    assert json.loads((tmp_path / "decisions.json").read_text())["kept"] == r["kept"]
    assert (tmp_path / "run_log.jsonl").read_text().count("\n") == 1 + 15 * 3


def test_invalid_decision_falls_back(data_csv, tmp_path):
    bad = {"keep": [1, 2], "reasons": {}, "swaps": ""}
    r = run(data_csv, tmp_path, FakeLLM({"decide": [bad, bad]}))
    assert r["fallback_to_scorer"] is True
    assert r["decision_errors"] == snapshot(['keep has 2 ids, need exactly 5'])
    assert r["kept"] == run(data_csv, tmp_path, FakeLLM())["kept"]


def test_decision_retry_succeeds(data_csv, tmp_path):
    llm = FakeLLM({"decide": [{"keep": [], "reasons": {}}]})
    r = run(data_csv, tmp_path, llm)
    assert r["fallback_to_scorer"] is False
    assert [e["task"] for e in llm.log[:2]] == ["decide", "decide"]
    assert llm.log[1]["payload"]["errors"] == ["keep has 0 ids, need exactly 5"]


def test_email_rewrite_then_review(data_csv, tmp_path):
    bad = {"subject": "Hi", "body": "Your book was borrowed 999 times"}
    rejected = {"problems": ["cold"]}
    llm = FakeLLM({"email": [bad] * 30, "critic": [rejected] * 30})
    r = run(data_csv, tmp_path, llm)
    first = next(b for b in r["books"] if b["decision"] == "drop" and b["title"])
    assert first["email_status"] == "needs_review"
    assert first["email_problems"] == snapshot(["numbers not in the facts: ['999']", 'cold'])


def test_email_fixed_on_rewrite(data_csv, tmp_path):
    llm = FakeLLM({"critic": [{"problems": ["cold"]}]})
    r = run(data_csv, tmp_path, llm)
    first = next(b for b in r["books"] if b["decision"] == "drop" and b["title"])
    assert first["email_status"] == "ready"


def test_malformed_critic_flags(data_csv, tmp_path):
    r = run(data_csv, tmp_path, FakeLLM({"critic": [{}] * 30}))
    first = next(b for b in r["books"] if b["decision"] == "drop" and b["title"])
    assert first["email_problems"] == ["critic returned no problems list"]


def test_jev_gate_skips_critic_when_low(data_csv, tmp_path):
    llm = FakeLLM({"gate": [{"p": 0.1}] * 15})
    run(data_csv, tmp_path, llm)
    assert [e["task"] for e in llm.log].count("critic") == 0


def test_jev_gate_high_runs_critic(data_csv, tmp_path):
    llm = FakeLLM({"gate": [{"p": 0.9}] * 15, "critic": [{"problems": ["cold"]}]})
    r = run(data_csv, tmp_path, llm)
    assert [e["task"] for e in llm.log].count("critic") == 16
    first = next(b for b in r["books"] if b["decision"] == "drop")
    assert first["email_status"] == "needs_review"
