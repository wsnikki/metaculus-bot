"""Combine the panel's answers into one forecast. Plain arithmetic, no model.

- Yes/no: average in log-odds, so three answers of 90% are not dragged down by rounding and one extreme
  answer counts for what it says. Each answer has already been limited by `calibrate`.
- Multiple choice: plain average for each option.
- Numbers and dates: average of the cumulative curves point by point. This is a mixture: where the panel
  disagrees the result is wider, which is what the log score rewards.
"""
from __future__ import annotations

import math


def logit(p: float) -> float:
    return math.log(p / (1 - p))


def expit(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def pool_binary(probabilities: list[float]) -> float:
    if not probabilities:
        raise ValueError("no answers to combine")
    if any(not 0 < p < 1 for p in probabilities):
        raise ValueError("every answer must be strictly between 0 and 1")
    return expit(sum(logit(p) for p in probabilities) / len(probabilities))


def pool_options(answers: list[dict[str, float]]) -> dict[str, float]:
    if not answers:
        raise ValueError("no answers to combine")
    names = list(answers[0])
    if any(set(answer) != set(names) for answer in answers):
        raise ValueError("the answers do not cover the same options")
    return {name: sum(answer[name] for answer in answers) / len(answers) for name in names}


def pool_cdfs(curves: list[list[float]]) -> list[float]:
    if not curves:
        raise ValueError("no answers to combine")
    if any(len(curve) != len(curves[0]) for curve in curves):
        raise ValueError("the curves have different lengths")
    return [sum(points) / len(curves) for points in zip(*curves)]
