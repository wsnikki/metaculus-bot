# Metaculus forecasting bot (personal side project of Sangnan Wu)

Not client work. Nothing from her employer or its clients may enter this folder: no code, documents, names, screenshots or data. Built only with her personal time, money and knowledge; that is also what keeps the bot eligible for prizes.

- Start here: `docs/STATUS.md` (where the work stands, the go-live checklist, the weekly check), `docs/HER-PART.md` (the steps only she can do), `README.md` (how the bot works and the commands). The decision and the odds are in the vault: `~/Life/20 Career/Side work/Next contests — check 2026-11-15.md`, section B.
- Dates: first scored round is the MiniBench of Mon 14 Dec 2026; the Spring 2027 season starts about 7 Jan 2027 (date not posted). `config/season.json` holds the dates the bot is allowed to start; it forecasts on nothing scored before them.
- Standard: we enter to score well, not just to run. The method is fixed in `README.md`: base rate first, then news, three models, limits applied by code. Change one thing at a time, note it in `docs/STATUS.md`, and judge it by the journal, not by feel.
- Tournament rules that bind every session (full text: the resources page linked in `docs/STATUS.md`):
  - No human in the loop. Never look at what the bot would say on an open or upcoming tournament question and then change the bot. Never rerun a question because the forecast looks wrong. One forecast per question.
  - Test only on the unscored `bot-testing-area`, on closed questions, or on the saved samples. `main.py` refuses `--no-publish` outside test mode for this reason.
  - The bot must post its reasoning as a private comment with every forecast (the template does this).
  - Do not email or message Metaculus or AskNews staff. If something needs asking, draft it for her.
- Money: season cap USD 100 of her own money, enforced by `bot/budget.py` (per call, per question, per run, per season; an unpriced model is refused). Develop against the fake model (`--mode dry_run`, USD 0). Say the figure before any paid run above USD 0.50 and write the spend in `docs/STATUS.md`. Do not raise a limit in `bot/config.py` or `config/season.json` without her say-so. Credits donated by Metaculus may only be used for this bot.
- Secrets live in the macOS Keychain and, for the scheduled runs, in the GitHub repository's Actions secrets. Services: `metaculus-bot-token`, `asknews-client-id`, `asknews-secret`, `openrouter-api-key` (shared with other projects), and `metaculus-bot-openrouter-key` (a key only for this bot; used first if present). Never in files, chat, logs or commits.
- Hers alone: the Metaculus account, the bot account and its token, the participation form and the credits request, the AskNews account and the message to AskNews, adding money to OpenRouter, creating the GitHub repository and choosing public or private, the season survey, tax form, bank details and any call with Metaculus. Do none of them.
- Profile proof: keep the README, the journal and a short write-up with real scores current. Commits under Sangnan Wu. No remote until she has created the repository.
- Sample questions and sample news in `samples/` are made up and labelled as made up.
- The bot follows the official template (`Metaculus/metac-bot-template`, `forecasting-tools` package). Keep `main.py` and the workflow file names as the template has them, so its instructions still apply.
- Shell: one command per call (no `&&`, `;`, pipes or `$( )`). Browsers headless only. Plain English, short answers; tell her the decision and the reason, not a menu.
