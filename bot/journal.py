"""Forecast journal: every forecast is written down when it is made and scored when the question resolves.

File: `data/journal.jsonl`, one JSON object per line:
{"post", "question", "url", "title", "type", "mode", "published", "made_at", "tier", "base", "panel":
 [{"model", "raw", "used", "cited", "note"}], "final", "guards", "evidence": {"items", "failures"},
 "usd", "closes", "resolves", "resolution": null | text}.

Scoring follows the trading lab's journal: the baseline is not 50%, it is the base rate that was written down
before the news was read. For resolved yes/no questions `score` gives the Brier score and the log score of
the posted forecast, of the base rate alone, and of each model's own answers. Skill = 1 - Brier / base-rate
Brier: above zero, the news and the panel added something to the base rate; below zero, they made it worse.
Too few resolved questions prove nothing either way; the count is always shown.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path


def read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def append(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as journal:
        journal.write(json.dumps(record) + "\n")


def published_questions(path: Path) -> set[int]:
    """Question ids already forecast on a scored tournament: each gets one forecast and no second run."""
    return {r["question"] for r in read(path) if r.get("published") and r.get("mode") == "tournament"}


def resolve(path: Path, lookup) -> int:
    """Fill in the resolution of every published forecast that lacks one. Returns how many were filled.

    `lookup(post_id)` returns the resolution as text ("yes", "no", an option, a number, "annulled") or None
    while the question is unresolved.
    """
    records, filled = read(path), 0
    for record in records:
        if record.get("published") and record.get("resolution") is None:
            resolution = lookup(record["post"])
            if resolution is not None:
                record["resolution"], filled = str(resolution), filled + 1
    if filled:
        scratch = path.with_suffix(".tmp")
        scratch.write_text("".join(json.dumps(record) + "\n" for record in records))
        os.replace(scratch, path)
    return filled


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _scores(pairs: list[tuple[float, int]]) -> dict:
    """Brier and log score for (probability, outcome) pairs."""
    return {"n": len(pairs),
            "brier": _mean([(p - outcome) ** 2 for p, outcome in pairs]),
            "log": _mean([math.log(p if outcome else 1 - p) for p, outcome in pairs])}


def score(records: list[dict]) -> dict:
    """Scores on resolved yes/no forecasts. `resolved` is 0 until something has resolved yes or no."""
    done = [(r, 1 if r["resolution"].casefold() == "yes" else 0) for r in records
            if r.get("type") == "binary" and str(r.get("resolution", "")).casefold() in ("yes", "no")]
    report = {"forecasts": len(records), "binary_resolved": len(done)}
    if not done:
        return report
    report["final"] = _scores([(r["final"], outcome) for r, outcome in done])
    anchored = [(r, outcome) for r, outcome in done if isinstance(r.get("base"), (int, float))]
    if anchored:
        base = _scores([(min(0.99, max(0.01, r["base"])), outcome) for r, outcome in anchored])
        final = _scores([(r["final"], outcome) for r, outcome in anchored])
        report["against_base_rate"] = {"n": len(anchored), "final_brier": final["brier"], "base_brier": base["brier"],
                                       "skill": 1 - final["brier"] / base["brier"] if base["brier"] else None}
    by_model: dict[str, list[tuple[float, int]]] = {}
    for record, outcome in done:
        for answer in record.get("panel", []):
            by_model.setdefault(answer["model"], []).append((answer["used"], outcome))
    report["by_model"] = {model: _scores(pairs) for model, pairs in by_model.items()}
    return report
