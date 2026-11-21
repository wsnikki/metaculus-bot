"""Calibration guards: limits applied by code after the models have answered.

The tournament uses a log score, so one confident miss costs more than many cautious answers gain. Three rules,
taken from the forecast loop in the trading lab and from what past bot makers reported:

1. No reason, no move. A panel answer that sits `MOVE` or more away from the base rate without citing an item
   that really is in the evidence pack is pulled halfway back to the base rate.
2. No extreme without evidence. The posted probability stays inside `FINAL_RANGE`. It may go out to
   `EVIDENCED_RANGE` only when most of the panel cited evidence and every answer is on the same far side.
   With no evidence fetched at all it stays inside `NO_EVIDENCE_RANGE`.
3. Nothing is impossible. Every multiple-choice option keeps a floor, and every numeric forecast is mixed
   with a little of a flat distribution so the tails never go to zero.

Nothing here makes a forecast more extreme, and nothing fills in a default when the models gave no answer.
"""
from __future__ import annotations

from bot import config
from bot.aggregate import expit, logit


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _points(move: float) -> str:
    return f"{abs(move) * 100:.0f} points"


def anchor_binary(probability: float, base_rate: float | None, cited: bool) -> tuple[float, str | None]:
    """One panel answer after rule 1. Returns the probability to use and a note if it was changed."""
    answer = clamp(probability, *config.ANSWER_RANGE)
    if base_rate is None or cited or abs(answer - base_rate) < config.MOVE - 1e-9:
        return answer, None
    base = clamp(base_rate, *config.ANSWER_RANGE)
    pulled = expit((logit(answer) + logit(base)) / 2)
    return pulled, (f"moved {_points(answer - base_rate)} from the base rate of {base_rate:.0%} with no cited "
                    f"evidence: pulled halfway back, from {answer:.1%} to {pulled:.1%}")


def final_binary(pooled: float, answers: list[float], cited: list[bool], has_evidence: bool) -> tuple[float, list[str]]:
    """The probability to post, after rule 2."""
    if not has_evidence:
        low, high, why = *config.NO_EVIDENCE_RANGE, "no evidence could be fetched"
    elif sum(cited) * 2 > len(cited) and (all(a >= 0.9 for a in answers) or all(a <= 0.1 for a in answers)):
        low, high, why = *config.EVIDENCED_RANGE, "the panel agrees and cites evidence"
    else:
        low, high, why = *config.FINAL_RANGE, "the test for an extreme answer was not passed"
    final = clamp(pooled, low, high)
    notes = [] if final == pooled else [f"limited from {pooled:.1%} to {final:.1%}: {why}"]
    return final, notes


def anchor_options(answer: dict[str, float], base: dict[str, float] | None, cited: bool) -> tuple[dict[str, float], str | None]:
    """One multiple-choice answer after rule 1: an uncited move on any option is halved for all of them."""
    if base is None or cited:
        return answer, None
    largest = max(abs(answer[name] - base[name]) for name in answer)
    if largest < config.MOVE - 1e-9:
        return answer, None
    pulled = {name: (answer[name] + base[name]) / 2 for name in answer}
    return pulled, f"moved {_points(largest)} from the base rates with no cited evidence: pulled halfway back"


def final_options(pooled: dict[str, float], has_evidence: bool) -> tuple[dict[str, float], list[str]]:
    """The option probabilities to post, after rules 2 and 3: a floor for each, a cap on the favourite."""
    names = list(pooled)
    floor = min(config.OPTION_FLOOR, 0.5 / len(names))
    cap = (config.FINAL_RANGE if has_evidence else config.NO_EVIDENCE_RANGE)[1]
    total = sum(pooled.values())
    shares = {name: pooled[name] / total for name in names}
    notes = []

    low = [name for name in names if shares[name] < floor]
    if low:
        room = 1 - floor * len(low)
        rest = sum(shares[name] for name in names if name not in low)
        shares = {name: floor if name in low else shares[name] * room / rest for name in names}
        notes.append(f"raised {len(low)} option(s) to the floor of {floor:.1%}")

    top = max(names, key=shares.get)
    if len(names) > 1 and shares[top] > cap:
        others = 1 - shares[top]
        notes.append(f"limited {top!r} from {shares[top]:.1%} to {cap:.1%}")
        shares = {name: cap if name == top else shares[name] * (1 - cap) / others for name in names}
    return shares, notes


def widen_cdf(cdf: list[float], has_evidence: bool) -> tuple[list[float], str]:
    """A numeric forecast after rule 3: mixed with a straight line between its own end points."""
    weight = config.TAIL_WEIGHT if has_evidence else config.NO_EVIDENCE_TAIL_WEIGHT
    first, last, steps = cdf[0], cdf[-1], len(cdf) - 1
    mixed = [(1 - weight) * height + weight * (first + (last - first) * i / steps) for i, height in enumerate(cdf)]
    return mixed, f"mixed with {weight:.0%} of a flat distribution"
