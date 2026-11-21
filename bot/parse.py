"""Read the final answer out of a model's text. No second model is used for parsing.

Each prompt asks for fixed closing lines. These functions take the last such lines in the text, so a draft
earlier in the reasoning is ignored, and raise `ParseError` when the answer is missing or malformed. A failed
parse drops that one panel answer; it is never replaced by a default.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone


class ParseError(ValueError):
    pass


_NUMBER = r"[-+\u2212]?\s?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?"
_DECOR = r"[\s*_`\"']*"   # markdown emphasis and quotes that models put around labels and values
_PROBABILITY = re.compile(rf"probability{_DECOR}[:=]{_DECOR}(?:about|around|approximately|~|≈)?\s*[<>]?\s*({_NUMBER})\s*(%|percent)?", re.I)
_BASE_RATE = re.compile(rf"base rate(?: used)?{_DECOR}[:=]{_DECOR}(?:about|around|approximately|~|≈)?\s*({_NUMBER})\s*(%|percent)?", re.I)
_PERCENTILE = re.compile(rf"^{_DECOR}(?:[-•]\s*)?{_DECOR}percentile\s+(\d{{1,2}}(?:\.\d+)?){_DECOR}[:=]{_DECOR}(.+?)\s*$", re.I | re.M)
_LEADING_NUMBER = re.compile(rf"^(?:about|around|approximately|roughly)?[^\d\-+\u2212]{{0,3}}({_NUMBER})(\s*)([a-zA-Z]*)", re.I)
_MAGNITUDE_WORDS = {"thousand", "million", "billion", "trillion"}
_MAGNITUDE_SUFFIXES = {"k", "K", "M", "MM", "B", "bn", "Bn"}   # only when written against the number, as in 5M
_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})(?:[T ](\d{2}:\d{2}(?::\d{2})?))?")
_CITED = re.compile(r"\[((?:[NW]\d+)(?:\s*[,;]\s*[NW]\d+)*)\]")
_ID = re.compile(r"[NW]\d+")


def _number(text: str) -> float:
    return float(text.replace(",", "").replace("\u2212", "-").replace(" ", ""))


def _share(number: str, percent_sign: str | None) -> float:
    """A stated chance as a fraction. "35%" and "35" are 0.35; "0.35" with no percent sign is 0.35 too."""
    value = _number(number)
    if not percent_sign and 0 <= value <= 1 and "." in number:
        return value
    return value / 100


def probability(text: str) -> float:
    """The last "Probability: NN%" in the text, as a fraction between 0 and 1."""
    found = _PROBABILITY.findall(text)
    if not found:
        raise ParseError('no "Probability: NN%" line in the answer')
    number, percent_sign = found[-1]
    value = _share(number, percent_sign)
    if not 0 <= value <= 1:
        raise ParseError(f"probability {number} is outside 0 to 100")
    return value


def base_rate(text: str) -> float | None:
    """The last "Base rate: NN%" in the text, or None if there is none or it is out of range."""
    found = _BASE_RATE.findall(text)
    if not found:
        return None
    value = _share(*found[-1])
    return value if 0 <= value <= 1 else None


def cited(text: str) -> list[str]:
    """Evidence ids written in square brackets, such as [N2] or [N1, W1], in order, without repeats."""
    ids = [found for group in _CITED.findall(text) for found in _ID.findall(group)]
    return list(dict.fromkeys(ids))


def _clean_label(label: str) -> str:
    label = re.sub(r"^\s*(?:[-•*]|\d+[.)])\s*", "", label)          # bullets and numbering
    label = label.strip().strip("*_`\"'“”‘’").strip()
    return re.sub(r"\s+", " ", label).casefold()


def options(text: str, names: list[str]) -> dict[str, float]:
    """The last stated chance for every option, as fractions that sum to 1.

    Lines look like `Option name: 40%`. A leading "Option", bullets, numbering, quotes and bold marks are
    ignored. Every option must be given, and the total must be within 3 points of 100 before it is rescaled.
    """
    wanted = {_clean_label(name): name for name in names}
    wanted.update({_clean_label(f"option {name}"): name for name in names})
    found: dict[str, float] = {}
    for line in text.splitlines():
        label, separator, rest = line.rpartition(":")
        if not separator:
            continue
        name = wanted.get(_clean_label(label))
        match = re.match(rf"{_DECOR}({_NUMBER})\s*(%|percent)?", rest)
        if name is None or not match:
            continue
        found[name] = (_number(match.group(1)), bool(match.group(2)))
    absent = [name for name in names if name not in found]
    if absent:
        raise ParseError(f"no probability given for option(s): {', '.join(absent)}")
    values = [found[name][0] for name in names]
    as_fractions = not any(found[name][1] for name in names) and sum(values) <= 1.03
    shares = values if as_fractions else [value / 100 for value in values]
    total = sum(shares)
    if any(share < 0 for share in shares) or not 0.97 <= total <= 1.03:
        raise ParseError(f"option probabilities sum to {total * 100:.1f}, not 100")
    return {name: share / total for name, share in zip(names, shares)}


def _percentile_lines(text: str) -> list[tuple[float, str]]:
    """(percentile as a fraction, raw value text) for the last block of "Percentile N: value" lines."""
    found = [(float(p) / 100, value) for p, value in _PERCENTILE.findall(text)]
    if not found:
        raise ParseError('no "Percentile N: value" lines in the answer')
    start = len(found) - 1
    while start > 0 and found[start - 1][0] < found[start][0]:
        start -= 1          # walk back while the percentiles keep rising: that is one block
    block = found[start:]
    if len(block) < 3:
        raise ParseError(f"only {len(block)} percentile line(s) in the final answer; at least 3 are needed")
    return block


def percentiles(text: str) -> list[tuple[float, float]]:
    """The final numeric distribution: (percentile as a fraction, value), rising in both."""
    block = []
    for share, raw in _percentile_lines(text):
        match = _LEADING_NUMBER.match(raw)
        if not match:
            raise ParseError(f"percentile {share * 100:g} has no number: {raw!r}")
        gap, word = match.group(2), match.group(3)
        if word.casefold() in _MAGNITUDE_WORDS or (not gap and word in _MAGNITUDE_SUFFIXES):
            raise ParseError(f"percentile {share * 100:g} uses a magnitude word ({raw!r}); a plain number is required")
        block.append((share, _number(match.group(1))))
    if any(later[1] < earlier[1] for earlier, later in zip(block, block[1:])):
        raise ParseError("percentile values are not in rising order")
    return block


def date_percentiles(text: str) -> list[tuple[float, float]]:
    """The final date distribution: (percentile as a fraction, time as seconds since 1970, UTC)."""
    block = []
    for share, raw in _percentile_lines(text):
        match = _DATE.search(raw)
        if not match:
            raise ParseError(f"percentile {share * 100:g} has no YYYY-MM-DD date: {raw!r}")
        clock = match.group(2) or "00:00:00"
        clock = clock if clock.count(":") == 2 else clock + ":00"
        moment = datetime.fromisoformat(f"{match.group(1)}T{clock}").replace(tzinfo=timezone.utc)
        block.append((share, moment.timestamp()))
    if any(later[1] < earlier[1] for earlier, later in zip(block, block[1:])):
        raise ParseError("percentile dates are not in rising order")
    return block
