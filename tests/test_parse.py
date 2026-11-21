from datetime import datetime, timezone

import pytest

from bot import parse
from bot.parse import ParseError


# ---------------------------------------------------------------- yes/no

@pytest.mark.parametrize("text, expected", [
    ("Reasoning...\nProbability: 35%", 0.35),
    ("**Probability:** 35 %", 0.35),
    ("Probability: **7.5%**", 0.075),
    ("probability = 0.35", 0.35),
    ("Probability: 0.5%", 0.005),
    ("Probability: 35", 0.35),
    ("Probability: about 62 percent", 0.62),
    ("Probability: <1%", 0.01),
    ("Probability: 100%", 1.0),
])
def test_probability_formats(text, expected):
    assert parse.probability(text) == pytest.approx(expected)


def test_probability_takes_the_last_one():
    text = "A first guess: Probability: 80%\nOn reflection the evidence is thin.\nEvidence used: [N1]\nProbability: 55%"
    assert parse.probability(text) == pytest.approx(0.55)


@pytest.mark.parametrize("text", ["I think it is likely.", "Probability: high", "Probability: 140%", "Probability: -5%"])
def test_probability_refuses_what_it_cannot_read(text):
    with pytest.raises(ParseError):
        parse.probability(text)


def test_base_rate():
    assert parse.base_rate("Reference class: 12 of 40.\nBase rate: 30%") == pytest.approx(0.30)
    assert parse.base_rate("**Base rate used:** 12.5%") == pytest.approx(0.125)
    assert parse.base_rate("No number here") is None
    assert parse.base_rate("Base rate: 250%") is None


def test_cited_ids():
    assert parse.cited("See [N2] and [N1, W1]; again [N2]. Not ids: [ids, or none] [3] [X9]") == ["N2", "N1", "W1"]
    assert parse.cited("Evidence used: none") == []


# ---------------------------------------------------------------- multiple choice

OPTIONS = ["Nvidia", "Microsoft", "Apple", "Other"]


def test_options_plain():
    text = "Thinking...\nNvidia: 40%\nMicrosoft: 30%\nApple: 20%\nOther: 10%"
    assert parse.options(text, OPTIONS) == pytest.approx({"Nvidia": 0.4, "Microsoft": 0.3, "Apple": 0.2, "Other": 0.1})


def test_options_decorated_and_reordered():
    text = '- **Option Apple**: 20%\n- "Other": 10\n1. Microsoft: 30 %\n* nvidia: 40%'
    assert parse.options(text, OPTIONS) == pytest.approx({"Nvidia": 0.4, "Microsoft": 0.3, "Apple": 0.2, "Other": 0.1})


def test_options_as_fractions_and_rescaled():
    text = "Nvidia: 0.41\nMicrosoft: 0.30\nApple: 0.20\nOther: 0.10"      # sums to 1.01
    found = parse.options(text, OPTIONS)
    assert sum(found.values()) == pytest.approx(1.0)
    assert found["Nvidia"] == pytest.approx(0.41 / 1.01)


def test_options_takes_the_last_value_for_each():
    text = "Draft:\nNvidia: 70%\nMicrosoft: 10%\nApple: 10%\nOther: 10%\nFinal:\nNvidia: 40%\nMicrosoft: 30%\nApple: 20%\nOther: 10%"
    assert parse.options(text, OPTIONS)["Nvidia"] == pytest.approx(0.4)


def test_options_with_colon_in_name():
    names = ["Yes: before June", "Yes: June or later", "No"]
    text = "Yes: before June: 20%\nYes: June or later: 30%\nNo: 50%"
    assert parse.options(text, names) == pytest.approx({"Yes: before June": 0.2, "Yes: June or later": 0.3, "No": 0.5})


def test_options_missing_or_not_summing():
    with pytest.raises(ParseError, match="Other"):
        parse.options("Nvidia: 40%\nMicrosoft: 30%\nApple: 30%", OPTIONS)
    with pytest.raises(ParseError, match="sum"):
        parse.options("Nvidia: 40%\nMicrosoft: 30%\nApple: 20%\nOther: 30%", OPTIONS)


# ---------------------------------------------------------------- numbers and dates

def test_percentiles_plain_and_decorated():
    text = ("Reasoning.\nPercentile 5: 3.9\nPercentile 10: 4.0\n- Percentile 25: 4.2 %\n**Percentile 50:** 4.4\n"
            "Percentile 75: 4.6 (if hiring slows)\nPercentile 90: 4.9\nPercentile 95: 5.1")
    assert parse.percentiles(text) == [(0.05, 3.9), (0.10, 4.0), (0.25, 4.2), (0.50, 4.4), (0.75, 4.6), (0.90, 4.9), (0.95, 5.1)]


def test_percentiles_commas_signs_currency():
    text = "Percentile 10: -1,250.5\nPercentile 50: $2,000\nPercentile 90: 1,234,567"
    assert parse.percentiles(text) == [(0.10, -1250.5), (0.50, 2000.0), (0.90, 1234567.0)]


def test_percentiles_takes_the_last_block():
    text = ("Scenario A:\nPercentile 10: 1\nPercentile 50: 2\nPercentile 90: 3\n\nFinal answer:\n"
            "Percentile 10: 10\nPercentile 50: 20\nPercentile 90: 30")
    assert parse.percentiles(text) == [(0.10, 10.0), (0.50, 20.0), (0.90, 30.0)]


def test_percentiles_refuses_bad_answers():
    with pytest.raises(ParseError, match="no \"Percentile"):
        parse.percentiles("The answer is about 4.4")
    with pytest.raises(ParseError, match="rising"):
        parse.percentiles("Percentile 10: 5\nPercentile 50: 4\nPercentile 90: 6")
    with pytest.raises(ParseError, match="at least 3"):
        parse.percentiles("Percentile 10: 5\nPercentile 90: 6")
    with pytest.raises(ParseError, match="magnitude"):
        parse.percentiles("Percentile 10: 1.2 million\nPercentile 50: 1.5 million\nPercentile 90: 2 million")
    with pytest.raises(ParseError, match="magnitude"):
        parse.percentiles("Percentile 10: 120k\nPercentile 50: 150k\nPercentile 90: 200k")


def test_percentiles_keeps_units_that_are_not_magnitudes():
    assert parse.percentiles("Percentile 10: 5 m\nPercentile 50: 7 m\nPercentile 90: 9 m")[1] == (0.50, 7.0)


def test_date_percentiles():
    text = "Percentile 10: 2027-01-15\nPercentile 50: 2027-03-01 (most likely)\nPercentile 90: 2027-06-30T12:00:00Z"
    found = parse.date_percentiles(text)
    assert [share for share, _ in found] == [0.10, 0.50, 0.90]
    assert found[0][1] == datetime(2027, 1, 15, tzinfo=timezone.utc).timestamp()
    assert found[2][1] - found[1][1] > 100 * 86400
    with pytest.raises(ParseError, match="date"):
        parse.date_percentiles("Percentile 10: March 2027\nPercentile 50: April 2027\nPercentile 90: May 2027")
