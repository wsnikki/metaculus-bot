"""The money guard. No model call is made unless its worst-case price fits under every limit.

How it works:
- Before a call, `reserve` prices the worst case (the whole prompt plus the full output limit plus search
  fees) and refuses the call if that would pass the per-call, per-question, per-run or season limit.
- After the call, `settle` replaces the reservation with what the provider says it charged and appends one
  line to the ledger (`data/ledger.jsonl`). A call that died without an answer is charged at the worst case.
- A model with no price in `config/prices.json` is refused: an unknown price is treated as too expensive.
- The season total is the larger of two counts: the ledger, and what OpenRouter itself reports for the key
  since the season began (`remote_spent`). Either one reaching the cap stops all spending.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import count
from pathlib import Path

from bot import CONFIG, config

OPENROUTER_KEY_URL = "https://openrouter.ai/api/v1/key"


class BudgetExceeded(RuntimeError):
    """A call was refused. `scope` says which limit: price, call, question, run or season."""

    def __init__(self, scope: str, message: str):
        super().__init__(message)
        self.scope = scope


class Prices:
    """USD prices per model, from `config/prices.json`. Names starting with `fake/` are free."""

    def __init__(self, models: dict):
        self.models = models

    @classmethod
    def load(cls, path: Path | None = None) -> "Prices":
        return cls(json.loads((path or CONFIG / "prices.json").read_text())["models"])

    def _entry(self, model: str) -> tuple[dict, bool]:
        base, _, suffix = model.partition(":")
        if base.startswith("fake/"):
            return {"in": 0.0, "out": 0.0, "web_search": 0.0}, suffix == "online"
        if base not in self.models:
            raise BudgetExceeded("price", f"no price for model {base!r} in config/prices.json; the call is refused")
        return self.models[base], suffix == "online"

    def cost(self, model: str, in_tokens: float, out_tokens: float, searches: int | None = None) -> float:
        """Price of a call. `searches` None means: assume the most an online call may make."""
        entry, online = self._entry(model)
        if not online:
            searches = 0
        elif searches is None:
            searches = config.MAX_SEARCHES
        return (in_tokens * entry["in"] + out_tokens * entry["out"]) / 1e6 + searches * entry.get("web_search", 0.0)

    def worst_case(self, model: str, prompt_chars: int, max_tokens: int) -> float:
        """Upper bound for one call: three characters a token overstates the prompt for ordinary text."""
        return self.cost(model, prompt_chars / 3 + 50, max_tokens)

    def tier_cost(self, tier: config.Tier) -> float:
        """What one question typically costs on this tier."""
        total = self.cost(tier.outside, *config.NOMINAL_TOKENS["outside"])
        if tier.search:
            total += self.cost(tier.search, *config.NOMINAL_TOKENS["search"], searches=2)
        return total + sum(self.cost(model, *config.NOMINAL_TOKENS["panel"]) for model in tier.panel)


@dataclass(frozen=True)
class Reservation:
    key: int
    model: str
    question: str
    purpose: str
    usd: float


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def read_ledger(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


class Budget:
    def __init__(self, ledger_path: Path, prices: Prices, season: str, season_cap: float, *,
                 run_cap: float = config.RUN_CAP, question_cap: float = config.QUESTION_CAP,
                 call_cap: float = config.CALL_CAP, remote_spent: float = 0.0, now=_utc_now):
        self.ledger_path, self.prices, self.season = Path(ledger_path), prices, season
        self.season_cap, self.run_cap, self.question_cap, self.call_cap = season_cap, run_cap, question_cap, call_cap
        self.now = now
        records = [r for r in read_ledger(self.ledger_path) if r.get("season") == season]
        self.spent_before_run = max(sum(r.get("usd", 0.0) for r in records), remote_spent)
        self.questions_before_run = {r["question"] for r in records if r.get("question")}
        self.run_spent = 0.0
        self.question_spent: dict[str, float] = {}
        self._reserved: dict[int, Reservation] = {}
        self._keys = count(1)

    # ------------------------------------------------------------ totals

    def _held(self, question: str | None = None) -> float:
        return sum(r.usd for r in self._reserved.values() if question is None or r.question == question)

    @property
    def season_spent(self) -> float:
        return self.spent_before_run + self.run_spent

    @property
    def season_left(self) -> float:
        return self.season_cap - self.season_spent - self._held()

    def spent_on(self, question: str) -> float:
        return self.question_spent.get(question, 0.0)

    # ------------------------------------------------------------ the guard

    def reserve(self, model: str, prompt_chars: int, max_tokens: int, question: str, purpose: str) -> Reservation:
        """Hold the worst-case price of a call, or raise `BudgetExceeded` and make no call."""
        usd = self.prices.worst_case(model, prompt_chars, max_tokens)
        checks = (
            ("call", usd, self.call_cap),
            ("question", self.spent_on(question) + self._held(question) + usd, self.question_cap),
            ("run", self.run_spent + self._held() + usd, self.run_cap),
            ("season", self.season_spent + self._held() + usd, self.season_cap),
        )
        for scope, would_be, cap in checks:
            if would_be > cap + 1e-12:
                raise BudgetExceeded(scope, f"{purpose} call to {model} refused: it could bring the {scope} total to "
                                            f"USD {would_be:.4f}, over the limit of USD {cap:.2f}")
        held = Reservation(next(self._keys), model, question, purpose, usd)
        self._reserved[held.key] = held
        return held

    def settle(self, held: Reservation, *, reported_usd: float | None = None, in_tokens: int = 0,
               out_tokens: int = 0) -> float:
        """Record what the call cost: the provider's figure if it gave one, else tokens times the price list."""
        if reported_usd is not None:
            usd, source = float(reported_usd), "reported"
        else:
            usd, source = self.prices.cost(held.model, in_tokens, out_tokens), "estimated"
        self._record(held, usd, source, in_tokens, out_tokens)
        return usd

    def charge_worst_case(self, held: Reservation) -> None:
        """The call may have been billed but no answer came back: count the whole reservation."""
        self._record(held, held.usd, "worst_case", 0, 0)

    def release(self, held: Reservation) -> None:
        """The provider refused the call before doing any work: nothing was charged."""
        self._reserved.pop(held.key, None)

    def _record(self, held: Reservation, usd: float, source: str, in_tokens: int, out_tokens: int) -> None:
        self._reserved.pop(held.key, None)
        self.run_spent += usd
        self.question_spent[held.question] = self.spent_on(held.question) + usd
        self._append({"ts": self.now().isoformat(timespec="seconds"), "season": self.season, "question": held.question,
                      "purpose": held.purpose, "model": held.model, "usd": round(usd, 6), "source": source,
                      "in_tokens": in_tokens, "out_tokens": out_tokens})

    def _append(self, record: dict) -> None:
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.ledger_path, "a") as ledger:
            ledger.write(json.dumps(record) + "\n")
            ledger.flush()
            os.fsync(ledger.fileno())

    # ------------------------------------------------------------ pacing

    def choose_tier(self, expected_questions: int) -> str:
        """The dearest tier whose typical cost fits the money left, spread over the questions still to come."""
        done = len(self.questions_before_run | set(self.question_spent))
        left = max(expected_questions - done, config.MIN_EXPECTED_LEFT)
        allowance = self.season_left / left
        for name in config.PAID_TIERS:
            if self.prices.tier_cost(config.TIERS[name]) <= allowance:
                return name
        return config.PAID_TIERS[-1]

    # ------------------------------------------------------------ AskNews call quota (calls, not dollars)

    def note_asknews(self, calls: int, question: str) -> None:
        self._append({"ts": self.now().isoformat(timespec="seconds"), "season": self.season, "question": question,
                      "purpose": "asknews", "asknews_calls": calls, "usd": 0.0})

    def asknews_calls_this_month(self) -> int:
        month = self.now().strftime("%Y-%m")
        return sum(r.get("asknews_calls", 0) for r in read_ledger(self.ledger_path) if r["ts"].startswith(month))


def fetch_key_usage(api_key: str, get=None) -> dict:
    """What OpenRouter reports for this key: `usage` (USD spent so far), `limit` and `limit_remaining`."""
    if get is None:
        import httpx
        get = httpx.get
    response = get(OPENROUTER_KEY_URL, headers={"Authorization": f"Bearer {api_key}"}, timeout=30)
    response.raise_for_status()
    data = response.json()["data"]
    return {field: data.get(field) for field in ("usage", "limit", "limit_remaining")}


def remote_season_spend(key_usage: dict, usage_at_start: float | None) -> float:
    """Spend on the key since the season began. With no starting figure recorded, nothing can be said: 0."""
    if usage_at_start is None or key_usage.get("usage") is None:
        return 0.0
    return max(0.0, float(key_usage["usage"]) - float(usage_at_start))


def summary(ledger_path: Path, season: str) -> dict:
    """Totals for the status report."""
    records = [r for r in read_ledger(ledger_path) if r.get("season") == season]
    paid = [r for r in records if r.get("purpose") != "asknews"]
    questions = {r["question"] for r in paid if r.get("question")}
    by_model: dict[str, float] = {}
    for r in paid:
        by_model[r["model"]] = by_model.get(r["model"], 0.0) + r["usd"]
    total = sum(r["usd"] for r in paid)
    return {"usd": total, "questions": len(questions), "usd_per_question": total / len(questions) if questions else None,
            "by_model": dict(sorted(by_model.items(), key=lambda item: -item[1])),
            "asknews_calls": sum(r.get("asknews_calls", 0) for r in records)}
