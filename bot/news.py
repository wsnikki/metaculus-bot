"""The evidence pack: what was fetched for a question, each item with an id the models must cite.

Sources hand back plain items; `Pack` numbers them (`N1`, `N2` for news articles, `W1` for web-search notes).
A source that fails is written into the pack as failed, and the forecast goes ahead with what is there: the
calibration guard then keeps the answer away from the extremes. Nothing is filled in from memory.
"""
from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from bot import config
from bot.budget import Budget, BudgetExceeded
from bot.models import ModelClient


@dataclass(frozen=True)
class Item:
    kind: str          # "N" news article, "W" web-search note
    title: str
    text: str
    source: str = ""
    url: str = ""
    published: str = ""   # YYYY-MM-DD, or "" if unknown


@dataclass
class Pack:
    items: list[tuple[str, Item]] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)

    def add(self, found: list[Item]) -> None:
        for item in found:
            number = 1 + sum(1 for _, other in self.items if other.kind == item.kind)
            self.items.append((f"{item.kind}{number}", item))

    @property
    def ids(self) -> list[str]:
        return [item_id for item_id, _ in self.items]

    def as_text(self) -> str:
        lines = []
        for item_id, item in self.items:
            head = " | ".join(part for part in (item.published or "undated", item.title, item.source) if part)
            lines.append(f"[{item_id}] {head}\n{item.text}" + (f"\n{item.url}" if item.url else ""))
        if not lines:
            lines.append("Nothing could be fetched. There is no evidence here beyond the question itself.")
        lines += [f"(Source failed: {failure})" for failure in self.failures]
        return "\n\n".join(lines)


class FileNews:
    """Saved articles for the sample questions: `samples/news/<post id>.json`. No network."""
    name = "saved news"

    def __init__(self, folder: Path):
        self.folder = folder

    async def fetch(self, question, key: str, tier: config.Tier) -> list[Item]:
        path = self.folder / f"{question.id_of_post}.json"
        if not path.exists():
            return []
        return [Item(kind="N", **article) for article in json.loads(path.read_text())]


class AskNews:
    """News search through AskNews, free for registered bot makers within a monthly number of calls."""
    name = "AskNews"

    def __init__(self, budget: Budget):
        self.budget = budget
        self._one_at_a_time = asyncio.Lock()
        self._last_call = 0.0

    async def _search(self, sdk, query: str, strategy: str, n_articles: int, calls: int, key: str) -> list:
        loop = asyncio.get_running_loop()
        wait = self._last_call + config.ASKNEWS_SECONDS_BETWEEN_CALLS - loop.time()
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            response = await sdk.news.search_news(query=query, n_articles=n_articles, return_type="dicts",
                                                  strategy=strategy)
        finally:
            self._last_call = loop.time()
            self.budget.note_asknews(calls, key)
        return response.as_dicts or []

    async def fetch(self, question, key: str, tier: config.Tier) -> list[Item]:
        from asknews_sdk import AsyncAskNewsSDK

        used = self.budget.asknews_calls_this_month()
        if used >= config.ASKNEWS_MONTHLY_CALLS:
            raise RuntimeError(f"this month's {config.ASKNEWS_MONTHLY_CALLS} AskNews calls are used up")
        on_pace = config.ASKNEWS_MONTHLY_CALLS * self.budget.now().day / 31 + config.ASKNEWS_ARCHIVE_SLACK
        archive_until = min(on_pace, config.ASKNEWS_MONTHLY_CALLS)
        async with self._one_at_a_time:
            async with AsyncAskNewsSDK(client_id=os.getenv("ASKNEWS_CLIENT_ID"),
                                       client_secret=os.getenv("ASKNEWS_SECRET"),
                                       api_key=os.getenv("ASKNEWS_API_KEY"), scopes={"news"}) as sdk:
                articles = await self._search(sdk, question.question_text, "latest news", 6, 1, key)
                if used + 6 <= archive_until:   # the archive search costs 5 calls: only while the month is on pace
                    articles += await self._search(sdk, question.question_text, "news knowledge", 10, 5, key)
        seen, items = set(), []
        for article in sorted(articles, key=lambda a: a.pub_date, reverse=True):
            if article.article_url in seen:
                continue
            seen.add(article.article_url)
            items.append(Item(kind="N", title=article.eng_title, text=(article.summary or "")[:900],
                              source=article.source_id or "", url=str(article.article_url),
                              published=article.pub_date.strftime("%Y-%m-%d")))
        return items


class WebSearch:
    """One cheap search-enabled model call that lists dated facts. It is told not to forecast."""
    name = "web search"

    def __init__(self, client: ModelClient):
        self.client = client

    async def fetch(self, question, key: str, tier: config.Tier) -> list[Item]:
        if not tier.search:
            return []
        prompt = (
            "Search the web for the facts needed to answer the forecasting question below. Do not forecast.\n\n"
            f"Question: {question.question_text}\n\n"
            f"How it resolves: {question.resolution_criteria or 'not stated'}\n\n"
            f"Today is {datetime.now(timezone.utc):%Y-%m-%d}.\n\n"
            "Report, as short bullet points, each with its date and the name of the source:\n"
            "- the latest value or status of the thing the question asks about, and the date it was published;\n"
            "- anything scheduled before the deadline that could change it;\n"
            "- what forecasters, analysts or prediction markets currently expect, if you find it.\n"
            "If the source named in the resolution criteria can be read, quote what it shows now.\n"
            "Say plainly when you could not find something. Never invent a number or a date.")
        try:
            text = await self.client.ask(tier.search, prompt, max_tokens=config.MAX_TOKENS["search"], question=key,
                                         purpose="search", shape={"title": question.question_text})
        except BudgetExceeded as refused:
            if refused.scope in ("run", "season"):
                raise
            return []
        return [Item(kind="W", title="Web search notes", text=text[:4000], source=tier.search,
                     published=f"{datetime.now(timezone.utc):%Y-%m-%d}")]


async def gather(sources: list, question, key: str, tier: config.Tier) -> Pack:
    """Ask every source. A source that raises is recorded as failed, except when the money has run out."""
    pack = Pack()
    for source in sources:
        try:
            pack.add(await source.fetch(question, key, tier))
        except BudgetExceeded:
            raise
        except Exception as error:
            pack.failures.append(f"{source.name}: {type(error).__name__}: {str(error)[:200]}")
    return pack
