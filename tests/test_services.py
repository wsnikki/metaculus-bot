"""The two outside services, with the network replaced: what is sent, what is read back, what is charged."""
import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest

from bot import config, news
from bot.budget import Budget, Prices, read_ledger
from bot.models import NotBilled, OpenRouterClient

PRICES = Prices({"lab/model": {"in": 2.0, "out": 10.0, "web_search": 0.01}})


def budget(tmp_path) -> Budget:
    tenth = lambda: datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)      # on pace for 323 + 200 calls so far
    return Budget(tmp_path / "ledger.jsonl", PRICES, "test-season", 100.0, now=tenth)


def client(tmp_path, handler) -> tuple[OpenRouterClient, Budget]:
    b = budget(tmp_path)
    return OpenRouterClient(b, api_key="test-key", transport=httpx.MockTransport(handler)), b


def ask(openrouter, model="lab/model"):
    return asyncio.run(openrouter.ask(model, "What is the chance?", max_tokens=500, question="q1", purpose="panel"))


# ---------------------------------------------------------------- OpenRouter

def test_openrouter_request_and_reported_cost(tmp_path):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"], seen["body"] = str(request.url), request.headers["Authorization"], json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "Probability: 40%"}}],
                                         "usage": {"prompt_tokens": 12, "completion_tokens": 8, "cost": 0.0042}})

    openrouter, b = client(tmp_path, handler)
    assert ask(openrouter, "lab/model:online") == "Probability: 40%"
    assert seen["url"] == "https://openrouter.ai/api/v1/chat/completions" and seen["auth"] == "Bearer test-key"
    assert seen["body"]["model"] == "lab/model:online" and seen["body"]["max_tokens"] == 500
    assert seen["body"]["messages"] == [{"role": "user", "content": "What is the chance?"}]
    assert b.run_spent == pytest.approx(0.0042)
    row = read_ledger(tmp_path / "ledger.jsonl")[0]
    assert row["source"] == "reported" and row["in_tokens"] == 12 and "test-key" not in json.dumps(row)


def test_openrouter_without_a_reported_cost_uses_the_price_list(tmp_path):
    reply = {"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 500}}
    openrouter, b = client(tmp_path, lambda request: httpx.Response(200, json=reply))
    ask(openrouter)
    assert b.run_spent == pytest.approx(0.007)


@pytest.mark.parametrize("status", [401, 402, 429])
def test_openrouter_refusal_is_not_charged(tmp_path, status):
    openrouter, b = client(tmp_path, lambda request: httpx.Response(status, json={"error": {"message": "no"}}))
    with pytest.raises(NotBilled):
        ask(openrouter)
    assert b.run_spent == 0.0 and read_ledger(tmp_path / "ledger.jsonl") == []


def test_openrouter_server_error_is_charged_at_the_worst_case(tmp_path):
    openrouter, b = client(tmp_path, lambda request: httpx.Response(502, text="bad gateway"))
    with pytest.raises(httpx.HTTPStatusError):
        ask(openrouter)
    assert b.run_spent == pytest.approx(PRICES.worst_case("lab/model", len("What is the chance?"), 500))


def test_openrouter_empty_answer_is_an_error_but_still_paid_for(tmp_path):
    reply = {"choices": [{"message": {"content": None}}], "usage": {"cost": 0.02}}
    openrouter, b = client(tmp_path, lambda request: httpx.Response(200, json=reply))
    with pytest.raises(ValueError, match="empty"):
        ask(openrouter)
    assert b.run_spent == pytest.approx(0.02)


# ---------------------------------------------------------------- AskNews

def article(url, day, title="A title"):
    return SimpleNamespace(article_url=url, eng_title=title, summary="A summary. " * 200, source_id="wire",
                           pub_date=datetime(2026, 12, day, tzinfo=timezone.utc))


class FakeSdk:
    searches: list = []

    def __init__(self, **credentials):
        self.news = self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *error):
        return False

    async def search_news(self, query, n_articles, return_type, strategy):
        FakeSdk.searches.append(strategy)
        found = [article("https://a", 10), article("https://b", 12)] if strategy == "latest news" else \
            [article("https://b", 12), article("https://c", 1)]
        return SimpleNamespace(as_dicts=found)


@pytest.fixture
def asknews(tmp_path, monkeypatch):
    import asknews_sdk
    FakeSdk.searches = []
    monkeypatch.setattr(asknews_sdk, "AsyncAskNewsSDK", FakeSdk)
    monkeypatch.setattr(config, "ASKNEWS_SECONDS_BETWEEN_CALLS", 0)
    b = budget(tmp_path)
    return news.AskNews(b), b


QUESTION = SimpleNamespace(question_text="Will it happen?", id_of_post=1)


def test_asknews_both_searches_newest_first_without_repeats(asknews):
    source, b = asknews
    items = asyncio.run(source.fetch(QUESTION, "q1", config.TIERS["fake"]))
    assert FakeSdk.searches == ["latest news", "news knowledge"]
    assert [item.url for item in items] == ["https://b", "https://a", "https://c"]
    assert items[0].published == "2026-12-12" and len(items[0].text) <= 900 and items[0].kind == "N"
    assert b.asknews_calls_this_month() == 6           # 1 for the latest news, 5 for the archive


def test_asknews_skips_the_archive_when_the_month_is_ahead_of_pace(asknews):
    source, b = asknews
    b.note_asknews(600, "earlier")
    asyncio.run(source.fetch(QUESTION, "q1", config.TIERS["fake"]))
    assert FakeSdk.searches == ["latest news"]
    assert b.asknews_calls_this_month() == 601


def test_asknews_stops_at_the_monthly_limit_and_the_pack_says_so(asknews):
    source, b = asknews
    b.note_asknews(config.ASKNEWS_MONTHLY_CALLS, "earlier")
    pack = asyncio.run(news.gather([source], QUESTION, "q1", config.TIERS["fake"]))
    assert FakeSdk.searches == [] and pack.items == []
    assert "AskNews" in pack.failures[0] and "used up" in pack.failures[0]
    assert "Nothing could be fetched" in pack.as_text()


def test_pack_numbers_news_and_search_notes_separately():
    pack = news.Pack()
    pack.add([news.Item("N", "one", "text"), news.Item("W", "notes", "text"), news.Item("N", "two", "text", published="2026-12-01")])
    assert pack.ids == ["N1", "W1", "N2"]
    assert "[N2] 2026-12-01 | two" in pack.as_text() and "[N1] undated | one" in pack.as_text()
