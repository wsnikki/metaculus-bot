"""The prompts. Two per question type: the outside view (no news shown) and the panel (base rate plus evidence).

The order is the point: the base rate is written down before any model sees the news, and the panel is told
to treat the news as an adjustment to it. The closing lines of each prompt are what `parse` reads.
"""
from __future__ import annotations

from datetime import datetime, timezone

from forecasting_tools import (BinaryQuestion, DateQuestion, MetaculusQuestion, MultipleChoiceQuestion,
                               NumericQuestion)

from bot import config

RULES = """How this tournament resolves questions:
- Read the resolution criteria literally. The question resolves on those words, not on the spirit of the title.
- Assume the criteria have not been met yet, unless dated evidence shows that they have.
- Only what happens inside the question's window counts. Something that happened before the question opened \
does not resolve it, unless the criteria say so.
- If the criteria name a source, the answer is what that source will show, even if other sources differ.
- Scoring is logarithmic: a confident wrong answer loses far more than a cautious right answer gains."""


def _day(moment) -> str:
    return moment.strftime("%Y-%m-%d") if moment else "not stated"


def _question_block(question: MetaculusQuestion) -> str:
    part = f"\nThis is the part of a group question about: {question.group_question_option}" \
        if question.group_question_option else ""
    return f"""Today is {datetime.now(timezone.utc):%Y-%m-%d} (UTC).

QUESTION
{question.question_text}{part}

Background:
{question.background_info or "none given"}

Resolution criteria:
{question.resolution_criteria or "none given"}

Fine print:
{question.fine_print or "none"}

Question opened: {_day(question.open_time)}. Forecasts close: {_day(question.close_time)}. \
Answer due to be known by: {_day(question.scheduled_resolution_time)}.

{RULES}"""


def bounds(question: NumericQuestion | DateQuestion) -> tuple[str, str, str]:
    """Sentences about the lower and upper bound, and the unit, as in the official template."""
    if isinstance(question, DateQuestion):
        low, high, unit = question.lower_bound.date().isoformat(), question.upper_bound.date().isoformat(), ""
    else:
        low = question.lower_bound if question.nominal_lower_bound is None else question.nominal_lower_bound
        high = question.upper_bound if question.nominal_upper_bound is None else question.nominal_upper_bound
        unit = question.unit_of_measure or ""
    lower = (f"The question creator thinks the answer is likely not lower than {low} {unit}." if question.open_lower_bound
             else f"The answer cannot be lower than {low} {unit}.")
    upper = (f"The question creator thinks the answer is likely not higher than {high} {unit}." if question.open_upper_bound
             else f"The answer cannot be higher than {high} {unit}.")
    return lower.replace(" .", "."), upper.replace(" .", "."), unit


def _percentile_lines(example: str) -> str:
    return "\n".join(f"Percentile {p}: {example}" for p in config.PERCENTILES)


def _closing(question: MetaculusQuestion, outside: bool) -> str:
    """The fixed last lines of the answer for this type of question."""
    if isinstance(question, BinaryQuestion):
        return "Base rate: NN%" if outside else "Evidence used: [ids, or none]\nProbability: NN%"
    evidence = "" if outside else "Evidence used: [ids, or none]\n"
    if isinstance(question, MultipleChoiceQuestion):
        lines = "\n".join(f"{option}: NN%" for option in question.options)
        return f"{evidence}{lines}\n(one line for every option, in this order, whole option name, adding up to 100)"
    if isinstance(question, DateQuestion):
        return f"{evidence}{_percentile_lines('YYYY-MM-DD')}\n(earliest date first)"
    if isinstance(question, NumericQuestion):
        unit = question.unit_of_measure or "the unit the question asks for"
        return (f"{evidence}{_percentile_lines('number')}\n(lowest value first; plain numbers in {unit}; "
                "no words such as thousand or million, no scientific notation)")
    raise ValueError(f"no prompt for question type {type(question).__name__}")


def _range_lines(question: MetaculusQuestion) -> str:
    if isinstance(question, MultipleChoiceQuestion):
        return f"\n\nThe options are: {question.options}"
    if isinstance(question, (NumericQuestion, DateQuestion)):
        lower, upper, _ = bounds(question)
        return f"\n\n{lower}\n{upper}"
    return ""


def outside_view(question: MetaculusQuestion) -> str:
    if isinstance(question, BinaryQuestion):
        ask = "how often the outcome happened in that class"
        final = "the chance of Yes from history alone"
    elif isinstance(question, MultipleChoiceQuestion):
        ask = "how the outcomes were spread across the options in that class"
        final = "the chance of each option from history alone"
    else:
        ask = "what range of values that class produced, and where the value stands now if you know it"
        final = "your percentiles from history alone, set wide"
    return f"""{_question_block(question)}{_range_lines(question)}

YOUR TASK: THE OUTSIDE VIEW ONLY
Do not use or guess at recent news. Another step adds the news later.
1. Name the reference class: similar past situations whose outcome is known.
2. Say {ask}, with the count or period you rely on. If you cannot name a class, say so and use the status \
quo: what happens if nothing changes before the deadline.
3. Adjust only for the length of the window: in a short window, change is less likely.
Write at most 180 words. Then give {final}, ending with exactly these lines:
{_closing(question, outside=True)}"""


def panel(question: MetaculusQuestion, outside_text: str, evidence_text: str, has_evidence: bool) -> str:
    if isinstance(question, BinaryQuestion):
        discipline = f"""4. Move away from the base rate only as far as the cited evidence carries you. A move of more than \
{config.MOVE * 100:.0f} points with no cited item will be pulled back by the system.
5. Below {config.FINAL_RANGE[0]:.0%} or above {config.FINAL_RANGE[1]:.0%} is only for outcomes that dated evidence in the pack has all \
but settled."""
    elif isinstance(question, MultipleChoiceQuestion):
        discipline = f"""4. Move away from the base rates only as far as the cited evidence carries you. A move of more than \
{config.MOVE * 100:.0f} points on any option with no cited item will be pulled back by the system.
5. Leave some probability on every option: surprises happen, and an option at 0% that comes true is the worst \
possible score."""
    else:
        discipline = """4. Centre on what the evidence shows the value is now, if the pack gives it with a date; otherwise on the \
outside view.
5. Set the range wide. Nine times in ten the answer should land between your 5th and 95th percentile; \
forecasters are usually too narrow. Think of one way the answer ends up low and one way it ends up high."""
    no_evidence = "" if has_evidence else ("\nNo evidence could be fetched for this question. You have only the outside "
                                           "view and your own knowledge, which may be out of date: stay close to the outside view.\n")
    return f"""{_question_block(question)}{_range_lines(question)}

OUTSIDE VIEW (written before any news was read)
{outside_text or "No outside view is available. Work out the base rate yourself before you read the evidence."}

EVIDENCE PACK (each item has an id in square brackets)
{evidence_text}
{no_evidence}
YOUR TASK
1. Start from the outside view above. If you think it is wrong, say why in one sentence and state what you \
use instead.
2. Go through the evidence that bears on the resolution criteria and cite it by id, like [N2]. Dated facts and \
actions count for more than statements and opinions. Check each item's date against the question's window. Do \
not use a number that is in neither the pack nor the question unless you are sure of it, and say that it is \
from memory.
3. Say what would have to happen for the answer to go the other way, and how likely that is in the time left.
{discipline}
Write at most 250 words. Then end with exactly these lines:
{_closing(question, outside=False)}"""
