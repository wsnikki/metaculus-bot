"""Settings in one place: the model panels, the money limits and the calibration limits.

Every number here is a judgement that has not been scored yet. Change one at a time and note it in
docs/STATUS.md, so the journal can show whether the change helped.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date

from bot import CONFIG


@dataclass(frozen=True)
class Tier:
    """Which models answer one question. Every tier has three panel seats."""
    outside: str              # states the base rate before any news is shown
    search: str | None        # looks up current facts on the web (":online" turns on the provider's search)
    panel: tuple[str, str, str]


# Three labs in every paid tier: answers from different labs err in different directions.
TIERS = {
    "full": Tier(outside="openai/gpt-6.2-sol", search="openai/gpt-6-luna:online",
                 panel=("openai/gpt-6.2-sol", "anthropic/claude-sonnet-5.5", "google/gemini-4-hydrogen")),
    "lean": Tier(outside="openai/gpt-6.1-terra", search="openai/gpt-6-luna:online",
                 panel=("openai/gpt-6.1-terra", "google/gemini-3.8-flash", "anthropic/claude-haiku-5.5")),
    "minimal": Tier(outside="openai/gpt-6-luna", search=None,
                    panel=("openai/gpt-6-luna", "anthropic/claude-haiku-5.5", "openai/gpt-6-luna")),
    "fake": Tier(outside="fake/outside", search=None, panel=("fake/a", "fake/b", "fake/c")),
}
PAID_TIERS = ("full", "lean", "minimal")   # dearest first: pacing takes the first one the budget can carry

# Output limits per call (tokens). The budget guard reserves the price of the full limit before each call.
MAX_TOKENS = {"outside": 1200, "search": 1500, "panel": 3000}
# Typical sizes, used only to estimate what a tier costs per question when pacing the season.
NOMINAL_TOKENS = {"outside": (900, 800), "search": (700, 900), "panel": (4500, 1500)}
MAX_SEARCHES = 3              # searches reserved for one ":online" call
MAX_PROMPT_CHARS = 60_000     # a prompt longer than this is cut: keeps every call far below long-prompt pricing

# Money (USD). The season cap is in config/season.json.
CALL_CAP = 0.08               # no single model call may be able to cost more than this
QUESTION_CAP = 0.30           # all calls for one question
RUN_CAP = 3.00                # one run of the bot (one GitHub Actions job)
MIN_EXPECTED_LEFT = 100       # pacing never assumes fewer questions than this are still to come

# AskNews free plan for bot makers: 1,000 calls a month; a latest-news search is 1 call, an archive search 5.
ASKNEWS_MONTHLY_CALLS = 1000
ASKNEWS_ARCHIVE_SLACK = 200   # the archive search runs only while the month's use is under pace plus this
ASKNEWS_SECONDS_BETWEEN_CALLS = 12

# Calibration.
MOVE = 0.10                   # a move this far from the base rate needs a cited fact from the evidence pack
ANSWER_RANGE = (0.01, 0.99)   # what one panel answer may say
FINAL_RANGE = (0.03, 0.97)    # the posted probability, unless the evidence test below is passed
EVIDENCED_RANGE = (0.01, 0.99)
NO_EVIDENCE_RANGE = (0.05, 0.95)   # when no news or search result could be fetched at all
OPTION_FLOOR = 0.01           # every multiple-choice option keeps at least this
TAIL_WEIGHT = 0.03            # share of a flat distribution mixed into every numeric forecast
NO_EVIDENCE_TAIL_WEIGHT = 0.08
PERCENTILES = (5, 10, 25, 50, 75, 90, 95)


@dataclass(frozen=True)
class Season:
    name: str
    cap_usd: float
    expected_questions: int
    openrouter_usage_at_start: float | None
    tournaments: tuple[dict, ...]

    def tournaments_open_on(self, today: date) -> list[str]:
        """Ids of the scored tournaments the bot may forecast on today."""
        return [t["id"] for t in self.tournaments if date.fromisoformat(t["from"]) <= today]


def load_season(path=None) -> Season:
    raw = json.loads((path or CONFIG / "season.json").read_text())
    return Season(name=raw["name"], cap_usd=float(raw["cap_usd"]),
                  expected_questions=int(raw["expected_questions"]),
                  openrouter_usage_at_start=raw.get("openrouter_usage_at_start"),
                  tournaments=tuple(raw["tournaments"]))
