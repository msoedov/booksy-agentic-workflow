import httpx
import pytest
from inline_snapshot import snapshot

from booksy.agents import stray_numbers, validate_keep
from booksy.load import load
from booksy.score import pick, score


@pytest.fixture
def scored(data_csv):
    return score(load(data_csv)[0])


def test_scorer_pick_is_valid(scored):
    assert validate_keep([s.book.id for s in pick(scored)], scored) == []


@pytest.mark.parametrize(
    "mutate,expected",
    [
        (lambda k: k[:4], ["keep has 4 ids, need exactly 5"]),
        (lambda k: k[:4] + [k[0]], ["keep has duplicate ids"]),
        (lambda k: k[:4] + [3], ["ids not in shortlist: [3]"]),
        (lambda k: "1,2", ["keep must be a list of integer ids"]),
        (lambda k: ["1", "2"], ["keep must be a list of integer ids"]),
    ],
)
def test_invalid_keep(scored, mutate, expected):
    keep = [s.book.id for s in pick(scored)]
    assert validate_keep(mutate(keep), scored) == expected


def test_too_many_swaps_and_cap(scored):
    base = {s.book.id for s in pick(scored)}
    others = [s.book.id for s in scored[:8] if s.book.id not in base]
    keep = list(base)[:2] + others[:3]
    assert "more than 2 swaps from scorer_pick" in validate_keep(keep, scored)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Borrowed 15 times, rated 4.2", []),
        ("Rated 4.20 by patrons", []),
        ("Borrowed 99 times", ["99"]),
        ("Since 2017 and 3 months", ["3"]),
        ("", []),
    ],
)
def test_stray_numbers(text, expected):
    facts = {"times_borrowed": 15, "average_rating": 4.2, "year": 2017}
    assert stray_numbers(text, facts) == expected


@pytest.mark.parametrize(
    "answer,expected",
    [
        ({"answers": {"breaks_rules": {"noul": 0.42}}, "usage": {"cost": 0.00002}}, (0.42, 0.00002)),
        ({"answers": {"breaks_rules": {"noul": 1.5}}}, (None, 0.0)),
        ({"answers": {"breaks_rules": {"noul": True}}}, (None, 0.0)),
        ({"answers": {}}, (None, 0.0)),
    ],
)
def test_jev_parse(answer, expected):
    from booksy import jev

    http = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=answer)))
    assert jev.breaks_rules(http, {}, {}) == expected


@pytest.mark.parametrize(
    "handler",
    [
        lambda req: httpx.Response(500),
        lambda req: httpx.Response(200, text="not json"),
        lambda req: (_ for _ in ()).throw(httpx.ConnectError("down")),
    ],
)
def test_jev_failure_falls_back(handler):
    from booksy import jev

    http = httpx.Client(transport=httpx.MockTransport(handler))
    assert jev.breaks_rules(http, {}, {}) == (None, 0.0)


@pytest.mark.parametrize(
    "model,t_in,t_out,expected",
    [
        ("gpt-5.5", 1_000_000, 0, 5.0),
        ("openai/gpt-5.4-mini", 0, 1_000_000, 4.5),
        ("gpt-5.4-mini", 1000, 200, 0.00165),
        ("unknown-model", 1000, 200, None),
    ],
)
def test_call_cost(model, t_in, t_out, expected):
    from booksy.llm import call_cost

    cost = call_cost(model, t_in, t_out)
    assert cost == expected if expected is None else round(cost, 8) == expected


def test_cost_summary():
    from booksy.main import cost_summary

    log = [
        {"task": "email", "tokens_in": 100, "tokens_out": 50, "cost_usd": 0.001, "response": {}},
        {"task": "email", "tokens_in": 100, "tokens_out": 50, "cost_usd": 0.002, "response": {}},
        {"task": "gate", "response": {"p": 0.1}, "cost_usd": 0.00002},
        {"task": "critic", "model": "fake", "response": {}},
    ]
    assert cost_summary(log) == {
        "by_task": {
            "email": {"calls": 2, "tokens_in": 200, "tokens_out": 100, "cost_usd": 0.003},
            "gate": {"calls": 1, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.00002},
            "critic": {"calls": 1, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0},
        },
        "total_usd": 0.00302,
    }


@pytest.mark.parametrize(
    "condition,body,expected",
    [
        ("Fine", "Thanks, it was read and loved.", ["mentions wear but the book is in Fine condition"]),
        ("Good", "The wear shows it was enjoyed.", ["mentions wear but the book is in Good condition"]),
        ("Poor", "The wear shows it was read and loved.", []),
        ("Fine", "Thanks for sharing it.", []),
        ("Fine", "A little damage from all its adventures.", ["mentions wear but the book is in Fine condition"]),
        ("Fine", "The spine is scuffed.", ["mentions wear but the book is in Fine condition"]),
        ("Fine", "It has a loose binding now.", ["mentions wear but the book is in Fine condition"]),
        ("Fine", "Its well-thumbed pages tell the story.", ["mentions wear but the book is in Fine condition"]),
        ("Fine", "Readers loved it.", []),
    ],
)
def test_wear_check(condition, body, expected):
    from booksy.agents import WORN, _check
    from booksy.llm import FakeLLM

    facts = {"condition": condition, "worn": condition in WORN}
    assert _check(FakeLLM(), {"subject": "Hi", "body": body}, facts) == expected


def test_behind_keepers(scored):
    from booksy.agents import behind

    keepers = pick(scored)
    by_title = {s.book.title: s for s in scored}
    assert behind(keepers[0], keepers) == []
    assert behind(by_title["The Silent Patient"], keepers) == snapshot(['recent borrowing'])
    assert behind(by_title["Educated"], keepers) == snapshot(['recent borrowing', 'lifetime borrowing'])


def test_fallback_drops_model_reasons(scored):
    from booksy.agents import decide
    from booksy.llm import FakeLLM

    bad = {"keep": [1], "reasons": {"1": "Kept because it is great"}, "swaps": ""}
    d = decide(FakeLLM({"decide": [bad, bad]}), scored)
    assert (d.fallback, d.reasons) == (True, {})


def _csv(tmp_path, rows):
    p = tmp_path / "d.csv"
    p.write_text("h,h,h,h,h,h,h,h,h,h,h,h\n" + "".join(rows))
    return score(load(p)[0])


@pytest.mark.parametrize(
    "rows,expected",
    [
        ([f"T{i},A,Thriller,2000,Good,{i},{i},4.0,O,o@x,1,ok\n" for i in range(1, 9)], 5),
        ([f"T{i},A,Genre{i},2000,Good,{i},{i},4.0,O,o@x,1,ok\n" for i in range(1, 4)], 3),
    ],
)
def test_pick_fills_to_available(tmp_path, rows, expected):
    scored = _csv(tmp_path, rows)
    keep = [s.book.id for s in pick(scored)]
    assert (len(keep), validate_keep(keep, scored)) == (expected, [])
