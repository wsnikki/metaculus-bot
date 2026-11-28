# Status

Updated: Sat 28 Nov 2026.

## Summary
- Live set-up proven on 28 Nov: real keys, real models, forecasts posted to the unscored bot-testing-area with a private comment on each (10 of 10, checked through the Metaculus API).
- AskNews refused free access for Fall; the bot runs without it (news from the web-search call). Re-apply after 1 Jan 2027 (needs her LinkedIn identity badge).
- GitHub: public repo, secrets `METACULUS_TOKEN` and `OPENROUTER_API_KEY` (her shared key) set; key usage baseline recorded (USD 1.39 used of 5). The schedule stays disabled until she picks the money option.
- Her one decision (by Mon 7 Dec): add about USD 10 so the "lean" panel with web search can run (about USD 0.044 a question, about USD 5 for December), or "cheapest" ("minimal": no news at all, about USD 0.002 a question).
- First scored round: MiniBench, Mon 14 Dec 2026. The bot is set not to forecast anything scored before that day.
- Spent so far: USD 0.48 (three test runs on unscored questions).

## What is done
| Item | Evidence (commands run on 21 Nov, from this folder) |
|---|---|
| Bot on the official template (`forecasting-tools` 0.3.7) | `bot/forecaster.py` extends the template's `ForecastBot` |
| Dry run on five saved sample questions, no key, no network | `.venv/bin/python main.py --mode dry_run` printed "5 forecast(s) made, not posted, 0 failed. Model spend this run: USD 0.0000." |
| Tests for parsing, combining, limits, the budget guard, the two outside services (network replaced) and the dry run | `.venv/bin/python -m pytest -q` printed "100 passed" |
| Same tests and dry run in a clean Python 3.11 built from the lock file, as GitHub will build it | `uv sync --locked`, then `uv run --locked python -m pytest -q`: "100 passed"; the dry run printed the same five forecasts |
| Missing secrets give one instruction line each | `.venv/bin/python main.py --mode test_questions` printed three "Missing secret ..." lines and stopped |
| Free usage check against OpenRouter with your real key | Returned usage 0.458, limit 5, remaining 4.54 (USD) |
| Workflow files for the schedule, the test run and the tests | `.github/workflows/`; not run, because there is no repository yet |

## Rules check, 21 Nov 2026
Re-read today: the [resources page](https://www.metaculus.com/notebooks/38928/futureeval-resources-page/) (last changed 17 Nov), the [template README](https://github.com/Metaculus/metac-bot-template), the [participation form](https://forms.gle/aQdYMq9Pisrf1v7d8) and [GitHub's Actions billing page](https://docs.github.com/en/billing/concepts/product-billing/github-actions).

Not re-read today: the tournament rules page, the Fall 2026 page, the MiniBench page and the "participate" page. All four refused automated reading (HTTP 403). What the vault note says about who may enter, the Fall closing date and the MiniBench start date rests on its reading of 15 Nov.

| Point | Vault note of 15 Nov | What the pages say on 21 Nov |
|---|---|---|
| Credits request | Send it with the form by 22 Nov | "Credit requests are now closed for the Fall season. We plan to reopen applications a few weeks before the next season starts." Funding is "first come first serve" |
| Extra credits | "an initial ~$100", more after a good first MiniBench | Same, plus: "Open-source bots have the potential to earn 2.5x more from performance grants" |
| AskNews | Open an account | Account with the same email as Metaculus, then a message to AskNews with bot name, email, name, LinkedIn and association. Limit: "1k calls per month, 4k calls total for the tournament"; an archive search counts as 5 calls. Renew each season |
| AskNews key | Not covered | The resources page says one `ASKNEWS_API_KEY`; the template still uses a client id and a secret. The bot accepts either |
| Bot token | "Create Bot", put the token in GitHub | Created under Settings, My Forecasting Bots. "Your first bot is your primary (prize-eligible) bot" |
| One forecast | Not covered | "Bot makers should only submit one forecast per question in these bot-only tournaments" |
| Comments | Not covered | "Bots are required to leave private comments on all questions they forecast" |
| MiniBench | New round every other Monday; current one began 16 Nov | About 60 questions a round; "Most MiniBench questions launch in the first few days of each round"; since 1 June 2026 questions are written and resolved by an AI. Next rounds by the two-week rule: 30 Nov, 14 Dec, 28 Dec [worked out] |
| Batches | Not covered | Usually 5 or fewer questions open at once, "on rare occasions up to ~10" |
| Models paid by donated credits | Not covered | Only OpenAI, Anthropic and Google through OpenRouter. The donated key is separate from your own account and may be used only for the bot |
| Spring 2027 start | About 7 Jan, not posted | Still not posted: "starts every September, January, and May" |
| Schedule cost | Not covered | GitHub Free includes USD 12 of Actions use a month for private repositories, about 2,000 minutes; public repositories are free. 72 runs a day needs more than that |
| Template | Runs every 20 minutes | Same: cron "7,27,47 * * * *". The template itself placed 21st in Summer 2026 |

No change found on the resources page in: prize rules, payment through Ramp, the ban on a human in the loop, the rule on commercial bots.

## Money
| | USD |
|---|---|
| Spent on this project | 0.00 |
| Season cap | 100.00 |
| Left on the shared OpenRouter key (21 Nov) | 4.54 |
| Typical cost of a question: full, lean, cheapest panel [estimate from list prices of 21 Nov] | 0.10, 0.05, 0.004 |
| A season of about 950 questions on the full panel [estimate] | 91 |

## Go-live checklist (Claude, after her steps)
| # | Step | Note |
|---|---|---|
| 1 | Check all secrets load: `.venv/bin/python main.py --mode test_questions --no-publish --tier minimal` | First paid run, under USD 0.05. Proves the three services answer |
| 2 | Read the answers in `data/journal.jsonl`; fix what the real models do differently from the fake one | Expect parsing surprises here |
| 3 | `.venv/bin/python main.py --mode baseline --force` | Records the key's usage as the season's starting point |
| 4 | Add the remote, push (needs her `gh auth refresh -s workflow`) | Do not create the repository; she does |
| 5 | Copy the secrets from the Keychain into the repository's Actions secrets with `gh secret set`, from a script, never printed | `METACULUS_TOKEN`, `OPENROUTER_API_KEY`, and the AskNews pair or `ASKNEWS_API_KEY` |
| 6 | If the repository is private: change the cron line to `27 * * * *` | Else the free minutes run out mid-month |
| 7 | Run the Test Bot workflow once; check the forecasts on Metaculus as the bot account | About USD 0.25 on the lean panel |
| 8 | Leave the schedule on. It does nothing scored before 14 Dec | `config/season.json` |
| 9 | Mon 14 Dec, evening UAE time: check that the first questions were forecast | Do not rerun any question |
| 10 | About 7 Jan 2027: point the bot at the Spring tournament | `.venv/bin/uv lock --upgrade-package forecasting-tools`, or put the tournament's id in `config/season.json` in place of `current` |

## Weekly check (Claude, Mondays)
1. `git pull`, then `.venv/bin/python main.py --mode status`: money, questions, cost per question.
2. `.venv/bin/python main.py --mode resolve`: scores against the base rate.
3. Read the failed runs in the repository's Actions tab. Fix faults; never rerun a question.
4. `.venv/bin/python main.py --mode prices`: prices still right, models still listed.
5. Open the [form](https://forms.gle/aQdYMq9Pisrf1v7d8): has the credits request reopened? If yes, tell her that day.
6. Write one line here: date, spend, forecasts, anything changed.

## Not proven
- AskNews calls: not run (no access this season).
- The scheduled and Test Bot workflows on GitHub: not run yet (local runs with the same commands passed). The step that saves the ledger back to the repository is new, not from the template.
- Count questions can get a negative lower percentile (question 43321: 5% at -0.31 on a count of officials); to look at on unscored questions before 14 Dec.
- Whether starting on 14 Dec with your own money affects the rule that "only the first MiniBench they enter will be evaluated" for extra credits. The page does not say.
- Every limit and threshold in `bot/config.py`. They are first choices, to be judged by the journal.

## Stop rules (from the decision note)
- Own model spend capped at USD 100 a season.
- Drop the bot after the Spring 2027 season if it ends outside the top 30%.

## Log
| Date | What |
|---|---|
| 21 Nov 2026 | Built on the template: base rate first, news, three models, limits by code, budget guard, journal. 100 tests pass, dry run works. Spend USD 0. |
| 27 Nov 2026 | On her say-so Claude created the public repo https://github.com/wsnikki/metaculus-bot and pushed `main` (gh token now has `workflow`). The scheduled "Forecast on new AI tournament questions" workflow is disabled until the secrets are set and she picks the money option. Her remaining part then: Metaculus and AskNews sign-up, the AskNews email. |
| 27 Nov 2026 | Claude (headless copy of her Brave) created the Metaculus bot `baserate-bot` (her first, prize-eligible bot) and stored its token in Keychain `metaculus-bot-token`. Participation form submitted (Non-Student Hobbyist, no credits), "Your response has been recorded". AskNews email to contact@asknews.app found in her Gmail Sent, 18:13. my.asknews.app showed the login page in the copy (not signed in there). |
| 28 Nov 2026 | AskNews replied (Robert Caulk, 27 Nov 19:56): Fall FutureEval free-access applications are closed; Spring applications open 1 Jan 2027; a LinkedIn profile with the verified identity badge is required. No AskNews credentials created. |
| 28 Nov 2026 | AskNews made optional (`keys.load_asknews`); 101 tests pass. Unscored test runs, not posted: minimal USD 0.019 for 10 forecasts (no news), lean USD 0.436 for 10 (web search). Then GitHub secrets set, baseline recorded, and a posted minimal run: "10 forecast(s) posted, 0 failed", USD 0.021; 10 private comments by baserate-bot found through the API. Season spend USD 0.48. |
