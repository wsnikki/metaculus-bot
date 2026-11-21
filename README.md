# Metaculus forecasting bot

A bot for the [Metaculus FutureEval bot tournaments](https://www.metaculus.com/notebooks/38928/futureeval-resources-page/). It reads each new question, writes down a base rate, fetches the news, asks three AI models, and posts one forecast with its reasons. It runs by itself on a schedule. Built on the official [template](https://github.com/Metaculus/metac-bot-template).

## Summary
- Status: built and tested with a fake model. It has not yet forecast a real question. See `docs/STATUS.md`.
- Method: base rate first, then news; three models from three labs; code limits how confident the answer may be.
- It handles yes/no, multiple-choice, numeric, discrete and date questions.
- It cannot spend more than USD 100 a season. A guard checks the price before every model call.
- Every forecast is logged, so the bot's own record shows whether the method works.

## How one question is answered
| Step | What happens | Where |
|---|---|---|
| 1 | One model gives the outside view: how often this kind of thing happened before. It is shown no news. | `bot/prompts.py`, `outside_view` |
| 2 | News is fetched from AskNews, and one cheap search-enabled model lists current facts. Each item gets an id such as `[N2]`. | `bot/news.py` |
| 3 | Three models from three labs each answer. They see the base rate and the evidence, and must cite item ids for any move away from the base rate. | `bot/prompts.py`, `panel` |
| 4 | Code reads each final answer. An answer it cannot read is dropped, never guessed. | `bot/parse.py` |
| 5 | Code applies the limits below and combines the answers. | `bot/calibrate.py`, `bot/aggregate.py` |
| 6 | The template posts the forecast and a private comment with the reasoning. The forecast is written to the journal. | `bot/forecaster.py`, `bot/journal.py` |

If fewer than two of the three models give a usable answer, the bot posts nothing for that question. It never falls back to 50%.

## The limits on confidence
| Rule | What the code does |
|---|---|
| No reason, no move | An answer 10 points or more from the base rate that cites no item from the evidence is pulled halfway back. |
| No extreme without evidence | The posted chance stays between 3% and 97%. It may reach 1% or 99% only if all three models are that far out and most cite evidence. With no evidence fetched at all, it stays between 5% and 95%. |
| Nothing is impossible | Each multiple-choice option keeps at least 1%. Each numeric forecast is mixed with a little of a flat distribution. |

These numbers are judgements. None has been scored yet.

## Money
| Limit | USD |
|---|---|
| One model call | 0.08 |
| One question | 0.30 |
| One run | 3.00 |
| One season | 100.00 |

- Before each call the guard prices the worst case and refuses the call if any limit would be passed.
- A model with no price in `config/prices.json` is refused.
- The season total is the larger of two counts: the bot's own ledger and what OpenRouter reports for the key.
- A typical question on the full panel should cost about USD 0.10, and at most USD 0.17 [estimate from list prices; no paid run yet].
- When money runs short the bot moves to cheaper models by itself, then stops.

## Commands (from this folder)
| Command | What it does | Cost |
|---|---|---|
| `.venv/bin/python main.py --mode dry_run` | Forecasts the five saved sample questions with the fake model. No key, no network, nothing posted. | 0 |
| `.venv/bin/python -m pytest -q` | Runs the tests. | 0 |
| `.venv/bin/python main.py --mode status` | Shows money spent, questions forecast and scores so far. | 0 |
| `.venv/bin/python main.py --mode prices` | Refreshes the price list from OpenRouter. | 0 |
| `.venv/bin/python main.py --mode baseline` | Records what the OpenRouter key had used when the season began. | 0 |
| `.venv/bin/python main.py --mode test_questions` | Forecasts the unscored test questions with real models and posts them. | A few cents |
| `.venv/bin/python main.py` | Forecasts open questions in the scored tournaments. The scheduled job runs this. | About 0.10 a question |
| `.venv/bin/python main.py --mode resolve` | Fetches results for past forecasts and scores them. | 0 |

Set-up once: `python3.12 -m venv .venv`, then `.venv/bin/pip install uv`, then `.venv/bin/uv sync --locked`.

## Running unattended
Three workflow files in `.github/workflows/`, with the same names as the template's:
- `run_bot_on_tournament.yaml`: every 20 minutes. Questions stay open for 3 hours.
- `test_bot.yaml`: by hand, on the test questions.
- `tests.yaml`: the tests and a dry run on every push.

Each run saves `data/ledger.jsonl` (spend) and `data/journal.jsonl` (forecasts) back to the repository. The secrets are stored in the repository's Actions secrets. There is no GitHub repository yet; see `docs/HER-PART.md`.

## What comes from the trading lab
The ideas, not the code, of `~/project/trading-lab` (`lab/journal.py` and `sense`):
- The base rate is stored before the model sees any news, and the model's answer is an adjustment to it.
- A move away from the base rate needs a cited fact that is really in the evidence.
- Every forecast is logged before the outcome and scored after, against its own base rate and not against 50%.

Nothing that reads market data was reused.

## What is not proven
- No real question has been forecast. The calls to Metaculus, OpenRouter and AskNews have not run with real keys, except the free OpenRouter usage check.
- Which models forecast best is not known. The panel is a choice from list prices and from what past winners reported.
- The limits above may be too tight or too loose. Only the journal can show it, and a few dozen resolved questions prove nothing either way.
