import json
import os
import time

import httpx

from booksy import jev

OPENAI_URL = "https://api.openai.com/v1"
OPENROUTER_URL = "https://openrouter.ai/api/v1"
RETRY = {429, 500, 502, 503, 504}
# USD per 1M tokens (input, output), from openrouter.ai/api/v1/models, Dec 2026.
PRICES = {"gpt-5.5": (5.0, 30.0), "gpt-5.4-mini": (0.75, 4.5), "gpt-5.4-nano": (0.2, 1.25)}


def call_cost(model: str, tokens_in: int, tokens_out: int) -> float | None:
    price = PRICES.get(model.removeprefix("openai/"))
    return (tokens_in * price[0] + tokens_out * price[1]) / 1e6 if price else None


class LLM:
    """OpenAI chat completions in JSON mode over plain HTTP. Uses OPENAI_API_KEY, else OPENROUTER_API_KEY.
    With OPENROUTER_API_KEY set, Jev gates emails before the critic (BOOKSY_JEV=0 turns it off)."""

    def __init__(self):
        if key := os.environ.get("OPENAI_API_KEY"):
            base, prefix = OPENAI_URL, ""
        elif key := os.environ.get("OPENROUTER_API_KEY"):
            base, prefix = OPENROUTER_URL, "openai/"
        else:
            raise RuntimeError("set OPENAI_API_KEY or OPENROUTER_API_KEY, or BOOKSY_FAKE=1")
        self.http = httpx.Client(base_url=base, headers={"Authorization": f"Bearer {key}"}, timeout=180)
        self.smart = os.environ.get("BOOKSY_MODEL", prefix + "gpt-5.5")
        self.fast = os.environ.get("BOOKSY_FAST_MODEL", prefix + "gpt-5.4-mini")
        jev_key = os.environ.get("OPENROUTER_API_KEY") if os.environ.get("BOOKSY_JEV", "1") != "0" else None
        self.jev = httpx.Client(headers={"Authorization": f"Bearer {jev_key}"}, timeout=20) if jev_key else None
        self.log: list[dict] = []

    def gate(self, facts: dict, email: dict) -> float | None:
        if not self.jev:
            return None
        p, cost = jev.breaks_rules(self.jev, facts, email)
        self.log.append({"task": "gate", "model": jev.MODEL, "payload": email, "response": {"p": p}, "cost_usd": cost})
        return p

    def _post(self, body: dict) -> dict:
        for attempt in range(3):
            r = self.http.post("/chat/completions", json=body)
            if r.status_code not in RETRY or attempt == 2:
                break
            time.sleep(2**attempt)
        r.raise_for_status()
        return r.json()

    def json(self, task: str, system: str, payload: dict, smart: bool = False) -> dict:
        model = self.smart if smart else self.fast
        resp = self._post({
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(payload)}],
            "response_format": {"type": "json_object"},
        })
        text = resp["choices"][0]["message"].get("content") or "{}"
        try:
            out = json.loads(text)
        except json.JSONDecodeError:
            out = {}
        u = resp.get("usage") or {}
        t_in, t_out = u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
        self.log.append({
            "task": task, "model": model, "payload": payload, "response": out,
            "tokens_in": t_in, "tokens_out": t_out, "cost_usd": call_cost(model, t_in, t_out),
        })
        return out


class FakeLLM:
    """Offline stand-in. Scripted responses per task are used first, then defaults."""

    def __init__(self, script: dict[str, list[dict]] | None = None):
        self.script = {k: list(v) for k, v in (script or {}).items()}
        self.log: list[dict] = []

    def json(self, task: str, system: str, payload: dict, smart: bool = False) -> dict:
        queue = self.script.get(task)
        out = queue.pop(0) if queue else getattr(self, "_" + task)(payload)
        self.log.append({"task": task, "model": "fake", "payload": payload, "response": out})
        return out

    def gate(self, facts: dict, email: dict) -> float | None:
        queue = self.script.get("gate")
        p = queue.pop(0)["p"] if queue else None
        self.log.append({"task": "gate", "model": "fake", "payload": email, "response": {"p": p}})
        return p

    def _decide(self, p: dict) -> dict:
        return {
            "keep": p["scorer_pick"],
            "reasons": {str(b["id"]): "ranked by recent demand, patron rating and condition" for b in p["books"]},
            "swaps": "",
        }

    def _email(self, p: dict) -> dict:
        f = p["facts"]
        body = (
            f"Hi {f['owner_name']},\n\n"
            f"Thank you for sharing {f['book']} with Booksy. It is one of the books leaving the collection this month: "
            f"{f['reason']}\n\nIt will be on its way back to you, and you are welcome to put it forward again "
            f"next month.\n\nThe Booksy curators"
        )
        return {"subject": f"{f['book']} is coming home this month", "body": body}

    def _critic(self, p: dict) -> dict:
        return {"problems": []}
