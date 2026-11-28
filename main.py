"""Entry point, kept at the same path as the official template's so its GitHub workflows carry over.

    python main.py                         scored tournaments that are open for this bot today (the workflow runs this)
    python main.py --mode test_questions   the unscored bot-testing-area, with real models and real posting
    python main.py --mode dry_run          saved sample questions, fake model, no key, no network, nothing posted
    python main.py --mode status           money spent, questions forecast, scores so far
    python main.py --mode baseline         note what the OpenRouter key had used when the season began (free)
    python main.py --mode resolve          fetch resolutions for past forecasts and score them
    python main.py --mode prices           refresh config/prices.json from OpenRouter's public price list (free)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

warnings.filterwarnings("ignore", message=r".*does not support cost tracking.*")
logging.getLogger("forecasting_tools.ai_models.model_tracker").setLevel(logging.ERROR)
logging.getLogger("LiteLLM").setLevel(logging.WARNING)
# The library warns about a missing token while it is imported; `keys.load` reports missing secrets instead.
logging.getLogger("forecasting_tools.helpers.metaculus_client").setLevel(logging.ERROR)

from forecasting_tools import ForecastReport, MetaculusClient  # noqa: E402
from forecasting_tools.data_models.data_organizer import DataOrganizer  # noqa: E402

from bot import CONFIG, DATA, ROOT, SAMPLES, budget as money, config, journal, keys, news  # noqa: E402
from bot.forecaster import AnchoredBot  # noqa: E402
from bot.models import FakeClient, OpenRouterClient  # noqa: E402

LEDGER, JOURNAL = DATA / "ledger.jsonl", DATA / "journal.jsonl"
TEST_TOURNAMENT = "bot-testing-area"


def load_sample_questions(folder: Path = SAMPLES / "questions") -> list:
    return [DataOrganizer.get_question_from_post_json(json.loads(path.read_text()))
            for path in sorted(folder.glob("*.json"))]


def _causes(error: BaseException):
    yield error
    for inner in getattr(error, "exceptions", ()):
        yield from _causes(inner)
    if error.__cause__ is not None:
        yield from _causes(error.__cause__)


def out_of_money(error: BaseException) -> bool:
    return any(isinstance(cause, money.BudgetExceeded) and cause.scope in ("run", "season") for cause in _causes(error))


def _readable(prediction) -> str:
    if isinstance(prediction, float):
        return f"{prediction:.1%}"
    if hasattr(prediction, "to_dict"):
        return ", ".join(f"{name} {share:.0%}" for name, share in prediction.to_dict().items())
    if hasattr(prediction, "get_percentiles_at_target_heights"):
        marks = prediction.get_percentiles_at_target_heights([0.05, 0.5, 0.95])
        show = (lambda v: datetime.fromtimestamp(v, tz=timezone.utc).strftime("%Y-%m-%d")) if prediction.is_date \
            else (lambda v: f"{v:,.4g}")
        return "5% / 50% / 95%: " + " / ".join(show(mark.value) for mark in marks)
    return str(prediction)


def print_summary(reports: list, spent: float, posted: bool) -> int:
    """One line per question. Returns the exit code: 1 if a question failed for a reason other than the budget."""
    done = [r for r in reports if isinstance(r, ForecastReport)]
    failed = [r for r in reports if isinstance(r, BaseException)]
    if not reports:
        print("No new questions to forecast on this run.")
    for report in done:
        print(f"OK    {report.question.page_url}  {report.question.question_text[:70]}\n      {_readable(report.prediction)}")
    for error in failed:
        label = "MONEY" if out_of_money(error) else "FAIL "
        print(f"{label} {type(error).__name__}: {str(error)[:300]}")
    verb = "posted" if posted else "made, not posted"
    print(f"{len(done)} forecast(s) {verb}, {len(failed)} failed. Model spend this run: USD {spent:.4f}.")
    return 1 if any(not out_of_money(error) for error in failed) else 0


# ------------------------------------------------------------------ modes

def dry_run(out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    for name in ("ledger.jsonl", "journal.jsonl"):
        (out / name).unlink(missing_ok=True)
    # A cap of zero: the run can only complete if every call was free.
    budget = money.Budget(out / "ledger.jsonl", money.Prices.load(), "dry-run", season_cap=0.0)
    bot = AnchoredBot(client=FakeClient(budget), sources=[news.FileNews(SAMPLES / "news")], budget=budget,
                      expected_questions=1, journal_path=out / "journal.jsonl", mode="dry_run", tier="fake",
                      publish_reports_to_metaculus=False, skip_previously_forecasted_questions=False)
    reports = asyncio.run(bot.forecast_questions(load_sample_questions(), return_exceptions=True))
    code = print_summary(reports, budget.run_spent, posted=False)
    print(f"Journal and ledger of this dry run: {out}")
    return code


def live(mode: str, tier: str | None, publish: bool) -> int:
    keys.load()
    season = config.load_season()
    usage = money.fetch_key_usage(os.environ["OPENROUTER_API_KEY"])
    if usage["limit_remaining"] is not None and usage["limit_remaining"] <= 0.05:
        print("The OpenRouter key has no credit left. Nothing was forecast.")
        return 0
    if usage["limit_remaining"] is not None and usage["limit_remaining"] < 2:
        print(f"Warning: the OpenRouter key has only USD {usage['limit_remaining']:.2f} left.")
    if season.openrouter_usage_at_start is None:
        print("Warning: no starting usage recorded for the key (run --mode baseline). Only the ledger limits spending.")
    budget = money.Budget(LEDGER, money.Prices.load(), season.name, season.cap_usd,
                          remote_spent=money.remote_season_spend(usage, season.openrouter_usage_at_start))
    if budget.season_left <= 0:
        print(f"Season cap of USD {season.cap_usd:.0f} reached (spent USD {budget.season_spent:.2f}). Nothing was forecast.")
        return 0

    metaculus = MetaculusClient()
    if mode == "test_questions":
        tournaments, tier = [TEST_TOURNAMENT], tier or "lean"      # practice is not scored: do not pay for the full panel
    else:
        today = datetime.now(timezone.utc).date()
        tournaments = [metaculus.CURRENT_AI_COMPETITION_ID if name == "current" else name
                       for name in season.tournaments_open_on(today)]
        if not tournaments:
            first = min(t["from"] for t in season.tournaments)
            print(f"No scored tournament is open for this bot before {first} (config/season.json). Nothing was forecast.")
            return 0

    client = OpenRouterClient(budget)
    sources = [news.WebSearch(client)]
    if keys.load_asknews():
        sources.insert(0, news.AskNews(budget))
    else:
        print("AskNews is not set up: news comes from the web-search call only.")
    bot = AnchoredBot(client=client, sources=sources, budget=budget,
                      expected_questions=season.expected_questions, journal_path=JOURNAL, mode=mode, tier=tier,
                      publish_reports_to_metaculus=publish, skip_previously_forecasted_questions=mode == "tournament",
                      metaculus_client=metaculus)

    async def run_all() -> list:
        reports = []
        for tournament in tournaments:
            reports += await bot.forecast_on_tournament(tournament, return_exceptions=True)
        return reports

    reports = asyncio.run(run_all())
    code = print_summary(reports, budget.run_spent, posted=publish)
    print(f"Season {season.name}: USD {budget.season_spent:.2f} of {season.cap_usd:.0f} spent.")
    return code


def status() -> int:
    season = config.load_season()
    spend = money.summary(LEDGER, season.name)
    print(f"Season {season.name}: USD {spend['usd']:.2f} of {season.cap_usd:.0f} spent on {spend['questions']} question(s)"
          + (f", USD {spend['usd_per_question']:.3f} each." if spend["questions"] else "."))
    for model, usd in spend["by_model"].items():
        print(f"  {model}: USD {usd:.2f}")
    print(f"AskNews calls recorded this season: {spend['asknews_calls']} (the free plan allows "
          f"{config.ASKNEWS_MONTHLY_CALLS} a month).")
    records = journal.read(JOURNAL)
    posted = [r for r in records if r.get("published") and r.get("mode") == "tournament"]
    print(f"Forecasts posted on scored tournaments: {len(posted)}; practice forecasts: {len(records) - len(posted)}.")
    print(json.dumps(journal.score(posted), indent=2))
    return 0


def baseline(force: bool) -> int:
    keys.load(["OPENROUTER_API_KEY"])
    usage = money.fetch_key_usage(os.environ["OPENROUTER_API_KEY"])
    path = CONFIG / "season.json"
    season = json.loads(path.read_text())
    print(f"OpenRouter key: used USD {usage['usage']}, limit {usage['limit']}, remaining {usage['limit_remaining']}.")
    if season["openrouter_usage_at_start"] is not None and not force:
        print(f"Starting usage is already recorded as {season['openrouter_usage_at_start']}; use --force to replace it.")
        return 0
    season["openrouter_usage_at_start"] = usage["usage"]
    path.write_text(json.dumps(season, indent=2) + "\n")
    print(f"Recorded {usage['usage']} as the starting usage for season {season['name']}.")
    return 0


def resolve() -> int:
    keys.load(["METACULUS_TOKEN"])
    metaculus = MetaculusClient()

    def lookup(post_id: int):
        question = metaculus.get_question_by_post_id(post_id)
        return None if isinstance(question, list) else question.resolution_string

    print(f"Resolutions filled in: {journal.resolve(JOURNAL, lookup)}")
    return status()


def refresh_prices() -> int:
    import httpx

    path = CONFIG / "prices.json"
    table = json.loads(path.read_text())
    listed = {model["id"]: model["pricing"] for model in httpx.get(table["source"], timeout=60).json()["data"]}
    for name, old in table["models"].items():
        if name not in listed:
            print(f"{name}: no longer listed by OpenRouter. Replace it in bot/config.py.")
            continue
        new = {"in": round(float(listed[name]["prompt"]) * 1e6, 6), "out": round(float(listed[name]["completion"]) * 1e6, 6),
               "web_search": float(listed[name].get("web_search") or 0)}
        if new != old:
            print(f"{name}: {old} -> {new}")
        table["models"][name] = new
    table["fetched"] = f"{datetime.now(timezone.utc):%Y-%m-%d}"
    path.write_text(json.dumps(table, indent=2) + "\n")
    print(f"Prices checked for {len(table['models'])} models.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Metaculus forecasting bot")
    parser.add_argument("--mode", default="tournament",
                        choices=["tournament", "test_questions", "dry_run", "status", "baseline", "resolve", "prices"])
    parser.add_argument("--tier", choices=config.PAID_TIERS, help="fix the model tier instead of pacing the budget")
    parser.add_argument("--no-publish", action="store_true", help="test_questions only: forecast without posting")
    parser.add_argument("--force", action="store_true", help="baseline only: replace the recorded starting usage")
    parser.add_argument("--out", type=Path, default=ROOT / "runs" / "dry", help="dry_run only: where to write")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(levelname)s %(message)s")

    if args.mode == "dry_run":
        return dry_run(args.out)
    if args.mode == "status":
        return status()
    if args.mode == "baseline":
        return baseline(args.force)
    if args.mode == "resolve":
        return resolve()
    if args.mode == "prices":
        return refresh_prices()
    if args.no_publish and args.mode != "test_questions":
        # Running the bot on open tournament questions without posting would be a preview, which the rules forbid.
        sys.exit("--no-publish is only allowed with --mode test_questions")
    return live(args.mode, args.tier, publish=not args.no_publish)


if __name__ == "__main__":
    sys.exit(main())
