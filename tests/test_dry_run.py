"""The whole pipeline on the saved sample questions, with the fake model: no key, no network, no money."""
import asyncio
import socket

import pytest
from forecasting_tools import (BinaryQuestion, DateQuestion, ForecastReport, MultipleChoiceQuestion, NumericQuestion)
from forecasting_tools.data_models.questions import DiscreteQuestion

import main
from bot import SAMPLES, config, journal, keys, news
from bot.budget import Budget, BudgetExceeded, Prices, read_ledger
from bot.forecaster import AnchoredBot
from bot.models import FakeClient

SECRETS = list(keys.REQUIRED) + [keys.ASKNEWS_API_KEY]
PANEL = config.TIERS["fake"].panel


@pytest.fixture(autouse=True)
def no_secrets_no_network(monkeypatch):
    for name in SECRETS:
        monkeypatch.delenv(name, raising=False)

    def refuse(*args, **kwargs):
        raise AssertionError("the dry run tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def make_bot(tmp_path, scripted=None, sources=None, **limits):
    budget = Budget(tmp_path / "ledger.jsonl", Prices.load(), "dry-run", limits.pop("season_cap", 0.0), **limits)
    client = FakeClient(budget, scripted)
    bot = AnchoredBot(client=client, sources=[news.FileNews(SAMPLES / "news")] if sources is None else sources,
                      budget=budget, expected_questions=1, journal_path=tmp_path / "journal.jsonl", mode="dry_run",
                      tier="fake", publish_reports_to_metaculus=False, skip_previously_forecasted_questions=False)
    return bot, client, budget


def questions_by_type():
    return {type(question): question for question in main.load_sample_questions()}


def forecast(bot, question):
    return asyncio.run(bot.forecast_questions([question], return_exceptions=True))[0]


def test_samples_cover_every_question_type():
    assert set(questions_by_type()) == {BinaryQuestion, MultipleChoiceQuestion, NumericQuestion, DiscreteQuestion, DateQuestion}


def test_dry_run_forecasts_every_sample(tmp_path):
    bot, client, budget = make_bot(tmp_path)
    questions = main.load_sample_questions()
    reports = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))
    assert all(isinstance(report, ForecastReport) for report in reports), reports
    assert len(reports) == len(questions) == 5

    for report in reports:
        question, prediction = report.question, report.prediction
        if isinstance(question, BinaryQuestion):
            assert config.FINAL_RANGE[0] <= prediction <= config.FINAL_RANGE[1]
        elif isinstance(question, MultipleChoiceQuestion):
            shares = prediction.to_dict()
            assert list(shares) == question.options
            assert sum(shares.values()) == pytest.approx(1.0)
            assert min(shares.values()) >= config.OPTION_FLOOR - 1e-9
        else:
            heights = [point.percentile for point in prediction.get_cdf()]      # what would be posted to Metaculus
            assert len(heights) == question.cdf_size
            assert all(later > earlier for earlier, later in zip(heights, heights[1:]))
            assert 0 <= heights[0] and heights[-1] <= 1
        # The comment the template would post keeps its three sections and carries our method lines.
        assert report.summary and report.research and report.first_rationale
        assert "*Base rate*" in report.explanation and "*Guards applied*" in report.explanation
        assert "*Total Cost*" not in report.explanation

    # One outside view and three panel seats for each question, all free.
    assert [purpose for purpose, _ in client.calls].count("outside") == 5
    assert sorted(model for purpose, model in client.calls if purpose == "panel") == sorted(PANEL * 5)
    assert budget.run_spent == 0.0

    records = journal.read(tmp_path / "journal.jsonl")
    assert [record["type"] for record in records].count("numeric") == 2
    assert all(len(record["panel"]) == 3 and record["published"] is False for record in records)
    assert {record["evidence"]["items"] for record in records} == {0, 1, 2}
    assert all(row["usd"] == 0.0 for row in read_ledger(tmp_path / "ledger.jsonl"))


def test_main_dry_run_command(tmp_path, capsys):
    assert main.dry_run(tmp_path) == 0
    printed = capsys.readouterr().out
    assert "5 forecast(s) made, not posted, 0 failed" in printed
    assert len(journal.read(tmp_path / "journal.jsonl")) == 5


def test_base_rate_is_asked_before_the_news_is_fetched(tmp_path):
    order = []

    class Source:
        name = "probe"
        async def fetch(self, question, key, tier):
            order.append("news")
            return []

    bot, client, _ = make_bot(tmp_path, sources=[Source()])
    original = client._send

    async def send(model, prompt, max_tokens, purpose, shape):
        order.append(purpose)
        if purpose == "outside":
            assert "EVIDENCE PACK" not in prompt
        else:
            assert "OUTSIDE VIEW (written before any news was read)" in prompt
        return await original(model, prompt, max_tokens, purpose, shape)

    client._send = send
    assert isinstance(forecast(bot, questions_by_type()[BinaryQuestion]), ForecastReport)
    assert order == ["outside", "news", "panel", "panel", "panel"]


def test_confident_answers_without_evidence_are_held_back(tmp_path):
    """Three models say 99% and cite nothing; the base rate was 20%; no news was fetched."""
    scripted = {("outside", "fake/outside"): "Base rate: 20%"}
    scripted.update({("panel", model): "It is certain.\nEvidence used: none\nProbability: 99%" for model in PANEL})
    bot, _, _ = make_bot(tmp_path, scripted, sources=[])
    report = forecast(bot, questions_by_type()[BinaryQuestion])
    assert report.prediction < 0.90
    assert report.prediction <= config.NO_EVIDENCE_RANGE[1]
    record = journal.read(tmp_path / "journal.jsonl")[0]
    assert record["base"] == 0.20
    assert all(answer["raw"] == 0.99 and answer["used"] < 0.99 and answer["note"] for answer in record["panel"])


def test_cited_evidence_lets_the_panel_move(tmp_path):
    """The same 99%, now citing an item that is in the pack, with all three agreeing."""
    scripted = {("outside", "fake/outside"): "Base rate: 20%"}
    scripted.update({("panel", model): "Settled by [N1].\nEvidence used: [N1]\nProbability: 99%" for model in PANEL})
    bot, _, _ = make_bot(tmp_path, scripted)
    report = forecast(bot, questions_by_type()[BinaryQuestion])
    assert report.prediction == pytest.approx(0.99)


def test_citing_an_item_that_is_not_in_the_pack_does_not_count(tmp_path):
    scripted = {("outside", "fake/outside"): "Base rate: 20%"}
    scripted.update({("panel", model): "Settled by [N9].\nEvidence used: [N9]\nProbability: 99%" for model in PANEL})
    bot, _, _ = make_bot(tmp_path, scripted)
    report = forecast(bot, questions_by_type()[BinaryQuestion])
    assert report.prediction < 0.90
    assert all(answer["cited"] == [] for answer in journal.read(tmp_path / "journal.jsonl")[0]["panel"])


def test_one_unreadable_answer_is_dropped_two_are_enough(tmp_path):
    bot, _, _ = make_bot(tmp_path, {("panel", "fake/b"): "I would rather not give a number."})
    report = forecast(bot, questions_by_type()[BinaryQuestion])
    assert isinstance(report, ForecastReport)
    assert len(report.errors) == 1 and "ParseError" in report.errors[0]
    assert len(journal.read(tmp_path / "journal.jsonl")[0]["panel"]) == 2


def test_two_unreadable_answers_mean_no_forecast_not_fifty_percent(tmp_path):
    scripted = {("panel", "fake/a"): "No number.", ("panel", "fake/b"): "No number either."}
    bot, _, _ = make_bot(tmp_path, scripted)
    result = forecast(bot, questions_by_type()[BinaryQuestion])
    assert isinstance(result, BaseException)
    assert journal.read(tmp_path / "journal.jsonl") == []


def test_no_outside_view_still_forecasts(tmp_path):
    bot, _, _ = make_bot(tmp_path, {("outside", "fake/outside"): "History is unclear and I give no number."})
    report = forecast(bot, questions_by_type()[BinaryQuestion])
    assert isinstance(report, ForecastReport)
    record = journal.read(tmp_path / "journal.jsonl")[0]
    assert record["base"] is None and any("not anchored" in guard for guard in record["guards"])


def test_a_failed_news_source_is_recorded_and_does_not_stop_the_forecast(tmp_path):
    class Broken:
        name = "broken source"
        async def fetch(self, question, key, tier):
            raise ConnectionError("down")

    bot, _, _ = make_bot(tmp_path, sources=[Broken()])
    report = forecast(bot, questions_by_type()[MultipleChoiceQuestion])
    assert isinstance(report, ForecastReport)
    assert "broken source: ConnectionError" in report.explanation
    assert max(report.prediction.to_dict().values()) <= config.NO_EVIDENCE_RANGE[1]


def test_numeric_answer_outside_the_range_is_dropped(tmp_path):
    wild = "Percentile 5: 900\nPercentile 50: 1000\nPercentile 95: 1100"        # the range is 3 to 7
    bot, _, _ = make_bot(tmp_path, {("panel", "fake/a"): wild})
    report = forecast(bot, questions_by_type()[NumericQuestion])
    assert isinstance(report, ForecastReport) and len(report.errors) == 1
    median = report.prediction.get_percentiles_at_target_heights([0.5])[0].value
    assert 3 < median < 7


def test_a_paid_model_cannot_be_called_in_a_dry_run(tmp_path, monkeypatch):
    monkeypatch.setitem(config.TIERS, "fake", config.Tier(outside="fake/outside", search=None,
                                                          panel=("openai/gpt-6.2-sol", "fake/b", "fake/c")))
    bot, client, budget = make_bot(tmp_path)
    report = forecast(bot, questions_by_type()[BinaryQuestion])
    assert isinstance(report, ForecastReport)                      # two free seats still answer
    assert ("panel", "openai/gpt-6.2-sol") not in client.calls     # the paid seat was refused before any call
    assert "season" in report.errors[0] and budget.run_spent == 0.0


def test_running_out_of_money_is_told_apart_from_a_fault(tmp_path):
    assert main.out_of_money(ExceptionGroup("wrapped", [RuntimeError("x"), BudgetExceeded("season", "cap")]))
    assert not main.out_of_money(ExceptionGroup("wrapped", [BudgetExceeded("question", "cap")]))
    assert not main.out_of_money(ValueError("parse"))


def test_season_cap_reached_stops_the_question_and_is_not_reported_as_a_fault(tmp_path, monkeypatch, capsys):
    paid = config.TIERS["full"]
    monkeypatch.setitem(config.TIERS, "fake", config.Tier(outside=paid.outside, search=None, panel=paid.panel))
    bot, client, budget = make_bot(tmp_path)                       # season cap is zero
    result = forecast(bot, questions_by_type()[BinaryQuestion])
    assert isinstance(result, BaseException) and main.out_of_money(result)
    assert client.calls == [] and budget.run_spent == 0.0
    assert main.print_summary([result], budget.run_spent, posted=False) == 0
    assert "MONEY" in capsys.readouterr().out


def test_already_posted_questions_are_not_forecast_twice(tmp_path):
    bot, client, _ = make_bot(tmp_path)
    question = questions_by_type()[BinaryQuestion]
    journal.append(tmp_path / "journal.jsonl", {"question": question.id_of_question, "published": True, "mode": "tournament"})
    bot.skip_previously_forecasted_questions = True
    assert asyncio.run(bot.forecast_questions([question], return_exceptions=True)) == []
    assert client.calls == []
