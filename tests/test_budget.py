import asyncio
import json

import pytest

from bot import config
from bot.budget import Budget, BudgetExceeded, Prices, fetch_key_usage, read_ledger, remote_season_spend, summary
from bot.models import ModelClient, NotBilled

PRICES = Prices({"lab/model": {"in": 2.0, "out": 10.0, "web_search": 0.01}, "lab/cheap": {"in": 0.1, "out": 0.5}})


def budget(tmp_path, **limits) -> Budget:
    return Budget(tmp_path / "ledger.jsonl", PRICES, "test-season", limits.pop("season_cap", 100.0), **limits)


# ---------------------------------------------------------------- prices

def test_worst_case_price():
    # 3,000 characters -> 1,000 + 50 tokens in at USD 2 a million; 1,000 tokens out at USD 10 a million.
    assert PRICES.worst_case("lab/model", 3000, 1000) == pytest.approx(1050 * 2e-6 + 1000 * 10e-6)
    # An online call also reserves the search fees.
    assert PRICES.worst_case("lab/model:online", 3000, 1000) == pytest.approx(
        1050 * 2e-6 + 1000 * 10e-6 + config.MAX_SEARCHES * 0.01)


def test_unknown_model_is_refused(tmp_path):
    with pytest.raises(BudgetExceeded) as refused:
        budget(tmp_path).reserve("lab/unlisted", 100, 100, "q1", "panel")
    assert refused.value.scope == "price"


def test_fake_models_are_free(tmp_path):
    assert PRICES.worst_case("fake/a", 10_000, 10_000) == 0.0
    zero = budget(tmp_path, season_cap=0.0)
    zero.settle(zero.reserve("fake/a", 10_000, 3000, "q1", "panel"), reported_usd=0.0)
    with pytest.raises(BudgetExceeded):
        zero.reserve("lab/cheap", 100, 100, "q1", "panel")


def test_every_configured_model_has_a_price():
    prices = Prices.load()
    for name in config.PAID_TIERS:
        tier = config.TIERS[name]
        assert len(tier.panel) == 3
        for model in (tier.outside, tier.search, *tier.panel):
            if model:
                assert prices.worst_case(model, 12_000, 1000) > 0


def test_one_question_on_the_dearest_tier_fits_the_limits():
    prices, tier = Prices.load(), config.TIERS["full"]
    calls = [(tier.outside, config.MAX_TOKENS["outside"]), (tier.search, config.MAX_TOKENS["search"])]
    calls += [(model, config.MAX_TOKENS["panel"]) for model in tier.panel]
    worst = [prices.worst_case(model, 20_000, max_tokens) for model, max_tokens in calls]
    assert max(worst) <= config.CALL_CAP
    assert sum(worst) <= config.QUESTION_CAP


# ---------------------------------------------------------------- the four limits

def test_call_limit(tmp_path):
    with pytest.raises(BudgetExceeded) as refused:
        budget(tmp_path, call_cap=0.01).reserve("lab/model", 3000, 2000, "q1", "panel")
    assert refused.value.scope == "call"


def test_question_limit_counts_spend_and_open_reservations(tmp_path):
    b = budget(tmp_path, question_cap=0.05)
    first = b.reserve("lab/model", 3000, 2000, "q1", "panel")            # holds about 0.022
    b.reserve("lab/model", 3000, 2000, "q1", "panel")                    # about 0.044 held
    with pytest.raises(BudgetExceeded) as refused:
        b.reserve("lab/model", 3000, 2000, "q1", "panel")
    assert refused.value.scope == "question"
    b.reserve("lab/model", 3000, 2000, "q2", "panel")                    # another question is not affected
    b.settle(first, reported_usd=0.001)                                  # the real cost was small: room again
    b.reserve("lab/model", 3000, 2000, "q1", "panel")


def test_run_limit(tmp_path):
    b = budget(tmp_path, run_cap=0.03)
    b.settle(b.reserve("lab/model", 3000, 2000, "q1", "panel"), reported_usd=0.02)
    with pytest.raises(BudgetExceeded) as refused:
        b.reserve("lab/model", 3000, 2000, "q2", "panel")
    assert refused.value.scope == "run"


def test_season_limit_holds_across_runs(tmp_path):
    first = budget(tmp_path, season_cap=0.05)
    first.settle(first.reserve("lab/model", 3000, 2000, "q1", "panel"), reported_usd=0.04)
    second = budget(tmp_path, season_cap=0.05)                          # a new run reads the ledger
    assert second.season_spent == pytest.approx(0.04)
    with pytest.raises(BudgetExceeded) as refused:
        second.reserve("lab/model", 3000, 2000, "q2", "panel")
    assert refused.value.scope == "season"
    assert second.season_spent <= 0.05


def test_season_limit_can_never_be_passed(tmp_path):
    b = budget(tmp_path, season_cap=1.0, run_cap=10.0, question_cap=10.0)
    refused = 0
    for n in range(200):
        try:
            held = b.reserve("lab/model", 3000, 2000, f"q{n}", "panel")
        except BudgetExceeded:
            refused += 1
            continue
        b.charge_worst_case(held)                                        # every call costs the most it could
    assert refused > 0
    assert b.season_spent <= 1.0
    assert sum(r["usd"] for r in read_ledger(tmp_path / "ledger.jsonl")) <= 1.0


def test_another_season_in_the_ledger_is_not_counted(tmp_path):
    old = Budget(tmp_path / "ledger.jsonl", PRICES, "old-season", 100.0)
    old.settle(old.reserve("lab/model", 3000, 2000, "q1", "panel"), reported_usd=0.05)
    assert budget(tmp_path).season_spent == 0.0


def test_remote_count_wins_when_it_is_higher(tmp_path):
    b = budget(tmp_path, season_cap=100.0, remote_spent=99.99)
    assert b.season_spent == pytest.approx(99.99)
    with pytest.raises(BudgetExceeded) as refused:
        b.reserve("lab/model", 3000, 2000, "q1", "panel")
    assert refused.value.scope == "season"


# ---------------------------------------------------------------- settling

def test_settle_uses_reported_cost_else_tokens(tmp_path):
    b = budget(tmp_path)
    assert b.settle(b.reserve("lab/model", 3000, 2000, "q1", "panel"), reported_usd=0.0123) == pytest.approx(0.0123)
    assert b.settle(b.reserve("lab/model", 3000, 2000, "q1", "panel"), in_tokens=1000, out_tokens=500) == pytest.approx(0.007)
    held = b.reserve("lab/model", 3000, 2000, "q1", "panel")
    b.charge_worst_case(held)
    b.release(b.reserve("lab/model", 3000, 2000, "q1", "panel"))
    rows = read_ledger(tmp_path / "ledger.jsonl")
    assert [row["source"] for row in rows] == ["reported", "estimated", "worst_case"]
    assert b.spent_on("q1") == pytest.approx(0.0123 + 0.007 + held.usd)
    assert b.season_left == pytest.approx(100.0 - b.spent_on("q1"))     # nothing is still held


class _Client(ModelClient):
    def __init__(self, budget, outcome):
        super().__init__(budget)
        self.outcome, self.sent = outcome, 0

    async def _send(self, model, prompt, max_tokens, purpose, shape):
        self.sent += 1
        self.prompt_chars = len(prompt)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def _ask(client):
    return asyncio.run(client.ask("lab/model", "x" * 3000, max_tokens=2000, question="q1", purpose="panel"))


def test_client_charges_reported_cost(tmp_path):
    b = budget(tmp_path)
    assert _ask(_Client(b, ("Probability: 40%", {"cost": 0.011, "prompt_tokens": 900, "completion_tokens": 300}))) == "Probability: 40%"
    assert b.run_spent == pytest.approx(0.011)


def test_client_makes_no_call_when_refused(tmp_path):
    client = _Client(budget(tmp_path, call_cap=0.001), ("text", {}))
    with pytest.raises(BudgetExceeded):
        _ask(client)
    assert client.sent == 0
    assert read_ledger(tmp_path / "ledger.jsonl") == []


def test_client_charges_worst_case_when_the_call_dies(tmp_path):
    b = budget(tmp_path)
    with pytest.raises(TimeoutError):
        _ask(_Client(b, TimeoutError("no answer")))
    assert b.run_spent == pytest.approx(PRICES.worst_case("lab/model", 3000, 2000))


def test_client_charges_nothing_when_the_provider_refuses(tmp_path):
    b = budget(tmp_path)
    with pytest.raises(NotBilled):
        _ask(_Client(b, NotBilled("HTTP 429")))
    assert b.run_spent == 0.0 and b.season_left == 100.0


def test_client_cuts_an_oversized_prompt(tmp_path):
    b = budget(tmp_path, call_cap=10.0, question_cap=10.0)
    client = _Client(b, ("ok", {"cost": 0.0}))
    asyncio.run(client.ask("lab/model", "x" * 500_000, max_tokens=100, question="q1", purpose="panel"))
    assert client.prompt_chars == config.MAX_PROMPT_CHARS
    assert b.run_spent == 0.0 and PRICES.worst_case("lab/model", config.MAX_PROMPT_CHARS, 100) < config.CALL_CAP


# ---------------------------------------------------------------- pacing, remote usage, summary

def test_pacing_steps_down_as_money_runs_short(tmp_path):
    prices = Prices.load()
    rich = Budget(tmp_path / "a.jsonl", prices, "s", 100.0)
    assert rich.choose_tier(expected_questions=950) == "full"
    half = Budget(tmp_path / "b.jsonl", prices, "s", 100.0, remote_spent=40.0)
    assert half.choose_tier(expected_questions=950) == "lean"
    poor = Budget(tmp_path / "c.jsonl", prices, "s", 100.0, remote_spent=97.0)
    assert poor.choose_tier(expected_questions=950) == "minimal"


def test_full_tier_fits_the_season(tmp_path):
    """The plan on paper: 950 questions on the full tier cost less than the cap."""
    assert Prices.load().tier_cost(config.TIERS["full"]) * 950 <= 100.0


def test_remote_usage():
    class Response:
        def raise_for_status(self): pass
        def json(self): return {"data": {"label": "sk-or-v1-abc...xyz", "usage": 12.5, "limit": 100, "limit_remaining": 87.5}}

    seen = {}
    def get(url, headers, timeout):
        seen.update(url=url, headers=headers)
        return Response()

    usage = fetch_key_usage("secret-key", get=get)
    assert usage == {"usage": 12.5, "limit": 100, "limit_remaining": 87.5}       # the key's label is not kept
    assert seen["headers"] == {"Authorization": "Bearer secret-key"}
    assert remote_season_spend(usage, 10.0) == pytest.approx(2.5)
    assert remote_season_spend(usage, None) == 0.0
    assert remote_season_spend(usage, 20.0) == 0.0


def test_asknews_calls_and_summary(tmp_path):
    b = budget(tmp_path)
    b.settle(b.reserve("lab/model", 3000, 2000, "q1", "panel"), reported_usd=0.02)
    b.settle(b.reserve("lab/cheap", 3000, 2000, "q2", "panel"), reported_usd=0.01)
    b.note_asknews(1, "q1")
    b.note_asknews(5, "q1")
    assert b.asknews_calls_this_month() == 6
    report = summary(tmp_path / "ledger.jsonl", "test-season")
    assert report["usd"] == pytest.approx(0.03) and report["questions"] == 2 and report["asknews_calls"] == 6
    assert list(report["by_model"]) == ["lab/model", "lab/cheap"]
    assert all(json.dumps(row) for row in read_ledger(tmp_path / "ledger.jsonl"))
