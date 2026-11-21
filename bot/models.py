"""Model calls. Every call goes through `ModelClient.ask`, and `ask` goes through the budget guard first.

`OpenRouterClient` is the paid one. `FakeClient` costs nothing and needs no key: it writes a well-formed
answer from the question's shape, so the whole pipeline can be developed and tested without spending.
"""
from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone

from bot import config
from bot.budget import Budget

OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"


class NotBilled(RuntimeError):
    """The provider turned the request down before doing any work."""


class ModelClient:
    def __init__(self, budget: Budget):
        self.budget = budget

    async def ask(self, model: str, prompt: str, *, max_tokens: int, question: str, purpose: str,
                  shape: dict | None = None) -> str:
        """One answer from one model. `shape` describes the expected answer; only the fake model reads it."""
        prompt = prompt[:config.MAX_PROMPT_CHARS]
        held = self.budget.reserve(model, len(prompt), max_tokens, question, purpose)
        try:
            text, usage = await self._send(model, prompt, max_tokens, purpose, shape or {})
        except NotBilled:
            self.budget.release(held)
            raise
        except BaseException:
            self.budget.charge_worst_case(held)
            raise
        self.budget.settle(held, reported_usd=usage.get("cost"), in_tokens=usage.get("prompt_tokens", 0),
                           out_tokens=usage.get("completion_tokens", 0))
        if not text.strip():
            raise ValueError(f"{model} returned an empty answer")
        return text

    async def _send(self, model: str, prompt: str, max_tokens: int, purpose: str, shape: dict) -> tuple[str, dict]:
        raise NotImplementedError


class OpenRouterClient(ModelClient):
    def __init__(self, budget: Budget, api_key: str | None = None, timeout: float = 180, transport=None):
        super().__init__(budget)
        self.api_key = api_key or os.environ["OPENROUTER_API_KEY"]
        self.timeout, self.transport = timeout, transport   # a transport is passed only by tests

    async def _send(self, model: str, prompt: str, max_tokens: int, purpose: str, shape: dict) -> tuple[str, dict]:
        import httpx

        body = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens,
                "reasoning": {"effort": "low"}, "usage": {"include": True}}
        headers = {"Authorization": f"Bearer {self.api_key}", "X-Title": "metaculus-bot"}
        async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as http:
            response = await http.post(OPENROUTER_CHAT_URL, json=body, headers=headers)
        if 400 <= response.status_code < 500:
            raise NotBilled(f"OpenRouter refused the call to {model}: HTTP {response.status_code} {response.text[:300]}")
        response.raise_for_status()
        data = response.json()
        if "error" in data and not data.get("choices"):
            raise RuntimeError(f"OpenRouter error for {model}: {str(data['error'])[:300]}")
        return data["choices"][0]["message"].get("content") or "", data.get("usage") or {}


class FakeClient(ModelClient):
    """Free stand-in for development. The same question and model always give the same answer.

    `scripted` maps (purpose, model) to a fixed text, for tests that need a particular answer.
    """

    def __init__(self, budget: Budget, scripted: dict | None = None):
        super().__init__(budget)
        self.scripted = scripted or {}
        self.calls: list[tuple[str, str]] = []

    async def _send(self, model: str, prompt: str, max_tokens: int, purpose: str, shape: dict) -> tuple[str, dict]:
        self.calls.append((purpose, model))
        usage = {"cost": 0.0, "prompt_tokens": len(prompt) // 4, "completion_tokens": 200}
        if (purpose, model) in self.scripted:
            return self.scripted[(purpose, model)], usage
        if purpose == "search":
            return "Fake search: no web search is made in fake mode.", usage
        seed = int(hashlib.sha256(f"{model}|{shape.get('title', '')}".encode()).hexdigest()[:8], 16)
        return _fake_answer(purpose, shape, seed), usage


def _fake_answer(purpose: str, shape: dict, seed: int) -> str:
    kind = shape.get("kind")
    evidence = shape.get("evidence") or []
    cite = f"[{evidence[seed % len(evidence)]}]" if evidence else "none"
    opening = ("Outside view (fake model): reference class and status quo considered."
               if purpose == "outside" else f"Fake panel answer. Evidence used: {cite}")
    if kind == "binary":
        if purpose == "outside":
            return f"{opening}\nBase rate: {10 + seed % 50}%"
        base = shape.get("base")
        if base is None:
            return f"{opening}\nProbability: {15 + seed % 60}%"
        shift = (seed % 17) - 8 if evidence else (seed % 7) - 3
        return f"{opening}\nBase rate used: {base * 100:.0f}%\nProbability: {min(98, max(2, base * 100 + shift)):.0f}%"
    if kind == "multiple_choice":
        names = shape["options"]
        weights = [1 + (seed >> (3 * i)) % 7 for i in range(len(names))]
        shares = [round(100 * weight / sum(weights)) for weight in weights]
        shares[0] += 100 - sum(shares)
        return opening + "\n" + "\n".join(f"{name}: {share}%" for name, share in zip(names, shares))
    if kind in ("numeric", "date"):
        low, high = shape["lower"], shape["upper"]
        centre = 0.35 + (seed % 30) / 100
        spread = 0.18 + (seed % 9) / 100
        lines = []
        for percentile in config.PERCENTILES:
            place = min(0.98, max(0.02, centre + spread * (percentile - 50) / 45))
            value = low + (high - low) * place
            shown = datetime.fromtimestamp(value, tz=timezone.utc).strftime("%Y-%m-%d") if kind == "date" else f"{value:,.2f}"
            lines.append(f"Percentile {percentile}: {shown}")
        return opening + "\n" + "\n".join(lines)
    raise ValueError(f"the fake model has no answer for a question of kind {kind!r}")
