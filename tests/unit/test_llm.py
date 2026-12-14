import json

import httpx
import pytest
from inline_snapshot import snapshot

from booksy import llm as llm_mod
from booksy.llm import LLM


def ok(content: str) -> httpx.Response:
    return httpx.Response(200, json={
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 1000, "completion_tokens": 200},
    })


def client(monkeypatch, responses: list[httpx.Response]) -> tuple[LLM, list[httpx.Request]]:
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(llm_mod.time, "sleep", lambda s: None)
    seen = []

    def handler(req):
        seen.append(req)
        return responses.pop(0)

    c = LLM()
    c.http = httpx.Client(base_url=llm_mod.OPENAI_URL, transport=httpx.MockTransport(handler))
    return c, seen


def test_json_request_and_log(monkeypatch):
    c, seen = client(monkeypatch, [ok('{"a": 1}')])
    assert c.json("email", "sys", {"x": 1}) == {"a": 1}
    assert str(seen[0].url) == "https://api.openai.com/v1/chat/completions"
    body = json.loads(seen[0].content)
    assert (body["model"], body["response_format"]) == ("gpt-5.4-mini", {"type": "json_object"})
    assert c.log[0] | {"payload": None} == snapshot({
        "task": "email", "model": "gpt-5.4-mini", "payload": None, "response": {"a": 1},
        "tokens_in": 1000, "tokens_out": 200, "cost_usd": 0.00165,
    })


@pytest.mark.parametrize(
    "responses,expected",
    [
        ([httpx.Response(429), httpx.Response(503), ok('{"a": 1}')], {"a": 1}),
        ([ok("not json")], {}),
        ([ok("")], {}),
    ],
)
def test_json_retry_and_bad_content(monkeypatch, responses, expected):
    c, _ = client(monkeypatch, responses)
    assert c.json("email", "sys", {}) == expected


@pytest.mark.parametrize("status", [429, 500, 400])
def test_json_gives_up(monkeypatch, status):
    c, seen = client(monkeypatch, [httpx.Response(status) for _ in range(3)])
    with pytest.raises(httpx.HTTPStatusError):
        c.json("email", "sys", {})
    assert len(seen) == (1 if status == 400 else 3)


def test_no_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        LLM()
