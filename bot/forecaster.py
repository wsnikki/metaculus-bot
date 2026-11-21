"""The bot: the official template's `ForecastBot` with our research, panel, guards, budget and journal.

The template (the `forecasting-tools` package) keeps doing what it does well: reading questions from
Metaculus, building the numeric curve Metaculus accepts, posting the forecast and the private comment, and
skipping questions already forecast. This class replaces the parts that decide the forecast:

    run_research           base rate first (no news shown), then the evidence pack
    _run_forecast_on_*     one panel seat answers; its answer is parsed and anchored to the base rate
    _aggregate_predictions the seats are pooled and the calibration limits are applied
    _run_individual_question  the result is written to the journal

A question with fewer than two usable panel answers gets no forecast at all; nothing falls back to 50%.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from forecasting_tools import (BinaryQuestion, DateQuestion, ForecastBot, MetaculusQuestion, MultipleChoiceQuestion,
                               NumericDistribution, NumericQuestion, Percentile, PredictedOptionList,
                               ReasonedPrediction)
from forecasting_tools.data_models.multiple_choice_report import PredictedOption

from bot import aggregate, calibrate, config, journal, news, parse, prompts
from bot.budget import Budget, BudgetExceeded
from bot.models import ModelClient


@dataclass
class QuestionState:
    """What is known about one question while it is being forecast."""
    key: str
    question_id: int | None
    tier_name: str
    tier: config.Tier
    pack: news.Pack = field(default_factory=news.Pack)
    outside_text: str = ""
    base: float | dict | None = None
    seat: int = 0
    answers: list[dict] = field(default_factory=list)
    guards: list[str] = field(default_factory=list)


def _kind(question: MetaculusQuestion) -> str:
    if isinstance(question, BinaryQuestion):
        return "binary"
    if isinstance(question, MultipleChoiceQuestion):
        return "multiple_choice"
    if isinstance(question, DateQuestion):
        return "date"
    if isinstance(question, NumericQuestion):
        return "numeric"
    return "other"


def _shape(question: MetaculusQuestion, state: QuestionState, base=None) -> dict:
    """What the expected answer looks like. Only the fake model reads this."""
    shape = {"kind": _kind(question), "title": question.question_text, "evidence": state.pack.ids, "base": base}
    if isinstance(question, MultipleChoiceQuestion):
        shape["options"] = question.options
    elif isinstance(question, DateQuestion):
        shape["lower"], shape["upper"] = question.lower_bound.timestamp(), question.upper_bound.timestamp()
    elif isinstance(question, NumericQuestion):
        shape["lower"], shape["upper"] = question.lower_bound, question.upper_bound
    return shape


class AnchoredBot(ForecastBot):
    def __init__(self, *, client: ModelClient, sources: list, budget: Budget, expected_questions: int,
                 journal_path: Path, mode: str, tier: str | None = None, **kwargs):
        super().__init__(research_reports_per_question=1, predictions_per_research_report=3,
                         required_successful_predictions=0.5,
                         extra_metadata_in_explanation=True, **kwargs)
        self.client, self.sources, self.budget = client, sources, budget
        self.expected_questions, self.journal_path, self.mode, self.tier = expected_questions, journal_path, mode, tier
        self._states: dict[int | None, QuestionState] = {}

    @classmethod
    def _llm_config_defaults(cls) -> dict:
        # The template's own model slots are not used: models are chosen per tier in bot/config.py.
        return {"default": "panel of three, see bot/config.py", "summarizer": "not used",
                "researcher": "AskNews and web search", "parser": "not used"}

    # ------------------------------------------------------------ one question, start to finish

    async def forecast_questions(self, questions, return_exceptions: bool = False):
        if self.skip_previously_forecasted_questions:
            done = journal.published_questions(self.journal_path)
            questions = [question for question in questions if question.id_of_question not in done]
        return await super().forecast_questions(questions, return_exceptions)

    async def _run_individual_question(self, question: MetaculusQuestion):
        try:
            report = await super()._run_individual_question(question)
            state = self._states.get(question.id_of_question)
            if state:
                journal.append(self.journal_path, self._journal_record(question, state, report.prediction))
            return report
        finally:
            self._states.pop(question.id_of_question, None)

    async def _state_for(self, question: MetaculusQuestion) -> QuestionState:
        """The state of the question being forecast; for a part of a conditional question, its parent's."""
        if question.id_of_question in self._states:
            return self._states[question.id_of_question]
        notepad = await self._get_notepad(question)
        return self._states[notepad.question.id_of_question]

    # ------------------------------------------------------------ research: base rate first, then evidence

    async def summarize_research(self, question: MetaculusQuestion, research: str) -> str:
        return "Not summarised: the outside view and the full evidence pack are in the research section."

    async def run_research(self, question: MetaculusQuestion) -> str:
        key = str(question.id_of_question)   # a group post holds several questions; each has its own money limit
        tier_name = self.tier or self.budget.choose_tier(self.expected_questions)
        state = QuestionState(key=key, question_id=question.id_of_question, tier_name=tier_name,
                              tier=config.TIERS[tier_name])
        self._states[question.id_of_question] = state

        if _kind(question) != "other":
            try:
                state.outside_text = await self.client.ask(
                    state.tier.outside, prompts.outside_view(question), max_tokens=config.MAX_TOKENS["outside"],
                    question=key, purpose="outside", shape=_shape(question, state))
                state.base = self._read_base(question, state.outside_text)
            except BudgetExceeded as refused:
                if refused.scope in ("run", "season"):
                    raise
                state.guards.append(f"no outside view: {refused}")
            except Exception as error:
                state.guards.append(f"no outside view: {type(error).__name__}: {str(error)[:200]}")
            if state.outside_text and state.base is None and _kind(question) in ("binary", "multiple_choice"):
                state.guards.append("the outside view gave no readable base rate: answers are not anchored")

        state.pack = await news.gather(self.sources, question, key, state.tier)
        return (f"Outside view, written before the evidence was fetched ({state.tier.outside}):\n\n"
                f"{state.outside_text or 'not available'}\n\nEvidence pack:\n\n{state.pack.as_text()}")

    @staticmethod
    def _read_base(question: MetaculusQuestion, text: str) -> float | dict | None:
        if isinstance(question, BinaryQuestion):
            return parse.base_rate(text)
        if isinstance(question, MultipleChoiceQuestion):
            try:
                return parse.options(text, question.options)
            except parse.ParseError:
                return None
        return None

    # ------------------------------------------------------------ the panel

    async def _ask_seat(self, question: MetaculusQuestion, state: QuestionState, base) -> tuple[str, str, list[str]]:
        """The next panel seat answers. Returns the model, its text and the evidence ids it cited that exist."""
        model = state.tier.panel[state.seat % len(state.tier.panel)]
        state.seat += 1
        prompt = prompts.panel(question, state.outside_text, state.pack.as_text(), bool(state.pack.items))
        text = await self.client.ask(model, prompt, max_tokens=config.MAX_TOKENS["panel"], question=state.key,
                                     purpose="panel", shape=_shape(question, state, base))
        return model, text, [item for item in parse.cited(text) if item in state.pack.ids]

    def _base_for(self, question: MetaculusQuestion, state: QuestionState):
        return state.base if question.id_of_question == state.question_id else None

    @staticmethod
    def _reasoning(model: str, text: str, note: str | None) -> str:
        return f"Model: {model}\n\n{text}" + (f"\n\nGuard: {note}" if note else "")

    async def _run_forecast_on_binary(self, question: BinaryQuestion, research: str) -> ReasonedPrediction[float]:
        state = await self._state_for(question)
        base = self._base_for(question, state)
        model, text, cited = await self._ask_seat(question, state, base)
        raw = parse.probability(text)
        used, note = calibrate.anchor_binary(raw, base, bool(cited))
        state.answers.append({"model": model, "raw": raw, "used": used, "cited": cited, "note": note})
        return ReasonedPrediction(prediction_value=used, reasoning=self._reasoning(model, text, note))

    async def _run_forecast_on_multiple_choice(self, question: MultipleChoiceQuestion,
                                               research: str) -> ReasonedPrediction[PredictedOptionList]:
        state = await self._state_for(question)
        base = self._base_for(question, state)
        model, text, cited = await self._ask_seat(question, state, base)
        raw = parse.options(text, question.options)
        used, note = calibrate.anchor_options(raw, base, bool(cited))
        state.answers.append({"model": model, "raw": raw, "used": used, "cited": cited, "note": note})
        return ReasonedPrediction(prediction_value=_option_list(used), reasoning=self._reasoning(model, text, note))

    async def _run_forecast_on_numeric(self, question: NumericQuestion,
                                       research: str) -> ReasonedPrediction[NumericDistribution]:
        return await self._forecast_curve(question, parse.percentiles)

    async def _run_forecast_on_date(self, question: DateQuestion,
                                    research: str) -> ReasonedPrediction[NumericDistribution]:
        return await self._forecast_curve(question, parse.date_percentiles)

    async def _forecast_curve(self, question, read_percentiles) -> ReasonedPrediction[NumericDistribution]:
        state = await self._state_for(question)
        model, text, cited = await self._ask_seat(question, state, None)
        stated = read_percentiles(text)
        curve = NumericDistribution.from_question(
            [Percentile(percentile=share, value=value) for share, value in stated], question)
        curve.get_cdf()   # raises here, for this seat only, if Metaculus would not accept the curve
        state.answers.append({"model": model, "raw": stated, "used": None, "cited": cited, "note": None})
        return ReasonedPrediction(prediction_value=curve, reasoning=self._reasoning(model, text, None))

    # ------------------------------------------------------------ pooling and the calibration limits

    async def _aggregate_predictions(self, predictions: list, question: MetaculusQuestion):
        state = self._states.get(question.id_of_question)
        if state is None or _kind(question) == "other":
            return await super()._aggregate_predictions(predictions, question)
        has_evidence = bool(state.pack.items)
        if isinstance(question, BinaryQuestion):
            cited = [bool(answer["cited"]) for answer in state.answers]
            final, notes = calibrate.final_binary(aggregate.pool_binary(predictions), predictions, cited, has_evidence)
        elif isinstance(question, MultipleChoiceQuestion):
            pooled = aggregate.pool_options([prediction.to_dict() for prediction in predictions])
            shares, notes = calibrate.final_options(pooled, has_evidence)
            final = _option_list(shares)
        else:
            curves = [prediction.get_cdf() for prediction in predictions]
            heights, note = calibrate.widen_cdf(
                aggregate.pool_cdfs([[point.percentile for point in curve] for curve in curves]), has_evidence)
            final = NumericDistribution.from_question(
                [Percentile(value=point.value, percentile=height) for point, height in zip(curves[0], heights)],
                question)
            notes = [note]
        state.guards += notes
        return final

    # ------------------------------------------------------------ the comment and the journal

    def _create_comment(self, question, research_prediction_collections, aggregated_prediction, final_cost,
                        time_spent_in_minutes) -> str:
        comment = super()._create_comment(question, research_prediction_collections, aggregated_prediction,
                                          final_cost, time_spent_in_minutes)
        # The template's own cost and model lines describe its unused model slots: replace them with ours.
        comment = "\n".join(line for line in comment.split("\n") if not line.startswith(("*Total Cost*", "*LLMs*")))
        state = self._states.get(question.id_of_question)
        if state is None:
            return comment
        base = f"{state.base:.0%}" if isinstance(state.base, float) else ("see outside view" if state.outside_text else "none")
        lines = ["*Method*: base rate written before the news is read; three models answer; code limits the result.",
                 f"*Models*: {', '.join(state.tier.panel)} ({state.tier_name} tier)",
                 f"*Base rate*: {base}",
                 f"*Evidence items*: {len(state.pack.items)}" + (f"; failed: {'; '.join(state.pack.failures)}" if state.pack.failures else ""),
                 f"*Guards applied*: {'; '.join(state.guards + [a['note'] for a in state.answers if a['note']]) or 'none'}",
                 f"*Model cost*: USD {self.budget.spent_on(state.key):.4f}"]
        return comment.replace("\n# RESEARCH", "\n" + "\n".join(lines) + "\n\n# RESEARCH", 1)

    def _journal_record(self, question: MetaculusQuestion, state: QuestionState, prediction) -> dict:
        if isinstance(prediction, PredictedOptionList):
            final = prediction.to_dict()
        elif isinstance(prediction, NumericDistribution):
            final = [[point.percentile, point.value] for point in
                     prediction.get_percentiles_at_target_heights([p / 100 for p in config.PERCENTILES])]
        elif isinstance(prediction, float):
            final = prediction
        else:
            final = prediction.model_dump(mode="json")
        day = lambda moment: moment.isoformat() if moment else None
        return {"post": question.id_of_post, "question": question.id_of_question, "url": question.page_url,
                "title": question.question_text, "type": _kind(question), "tournaments": question.tournament_slugs,
                "mode": self.mode, "published": self.publish_reports_to_metaculus,
                "made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tier": state.tier_name,
                "base": state.base, "panel": state.answers, "final": final, "guards": state.guards,
                "evidence": {"items": len(state.pack.items), "failures": state.pack.failures},
                "usd": round(self.budget.spent_on(state.key), 6), "closes": day(question.close_time),
                "resolves": day(question.scheduled_resolution_time), "resolution": None}


def _option_list(shares: dict[str, float]) -> PredictedOptionList:
    return PredictedOptionList(predicted_options=[PredictedOption(option_name=name, probability=share)
                                                  for name, share in shares.items()])
