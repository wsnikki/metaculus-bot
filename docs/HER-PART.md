# Your part: about one hour

## Summary
- Six steps, about 60 minutes in total. Best this weekend; the last safe day is Mon 7 Dec 2026.
- Do step 4 (AskNews) early: it needs a reply from a person and that can take days.
- The first scored round starts Mon 14 Dec. Claude needs the week before it to test with your real keys.
- One change from the plan: Metaculus has closed credit requests until shortly before the next season. So December runs on your own money, about USD 12. Step 5 is that decision.
- Secrets go into the Mac's Keychain with the commands below. Never paste a secret into a chat.
- Each `security` command asks for the value twice and shows nothing while you paste. That is normal.

## The steps
| # | Step | Time |
|---|---|---|
| 1 | Metaculus account | 5 min |
| 2 | Bot account and its token | 5 min |
| 3 | Participation form, first part | 5 min |
| 4 | AskNews account and message | 15 min, then wait for a reply |
| 5 | Money for December on OpenRouter | 10 min |
| 6 | GitHub repository, then tell Claude | 10 min |

### 1. Metaculus account
1. Open https://www.metaculus.com/ and click Sign up (top right).
2. Use an email you read. Prize mail and the season survey go there.

### 2. Bot account and token
1. Open https://www.metaculus.com/accounts/settings/bots/ ("My Forecasting Bots").
2. Click Create Bot and give it a name. Suggestions: `anchor-first` or `baserate-bot`. The first bot you create is the one that can win prizes.
3. Click to copy its API key.
4. In Terminal, run this and paste the key when asked:

```
security add-generic-password -U -s metaculus-bot-token -a "$USER" -w
```

### 3. Participation form, first part
1. Open https://forms.gle/aQdYMq9Pisrf1v7d8
2. Email: the one from step 1.
3. Bot Username on Metaculus: the name from step 2.
4. Who are you: `Non-Student Hobbyist`.
5. The other questions on that page are optional. Leave them empty or answer in a line.
6. At "Do you want to apply for free LLM credits?" choose `No (submit form)`. The form says: "Credit requests are now closed for the Fall season. We plan to reopen applications a few weeks before the next season starts."
7. Submit. Claude checks the form each week and tells you the day requests reopen; the answers are drafted at the end of this page.

### 4. AskNews (free news search for bot makers)
1. Open https://my.asknews.app and create an account with the same email as in step 1.
2. Send this email to contact@asknews.app from that address (fill the three blanks):

```
Subject: Free access for a Metaculus FutureEval bot

Hello,
I am taking part in the Metaculus FutureEval bot tournament and would like the free access for bot makers.
1. Bot name: ______
2. AskNews registered email: ______
3. First and last name: Sangnan Wu
4. LinkedIn profile: ______
5. Association: independent
Thank you.
```

3. When they confirm, open https://my.asknews.app/en/settings/api-credentials and create credentials.
4. If the page gives a client ID and a secret, run these two, one at a time:

```
security add-generic-password -U -s asknews-client-id -a "$USER" -w
```

```
security add-generic-password -U -s asknews-secret -a "$USER" -w
```

5. If the page gives one API key instead, run this one:

```
security add-generic-password -U -s asknews-api-key -a "$USER" -w
```

The free plan is 1,000 calls a month. The bot counts its calls and stays under that.

### 5. Money for December (your decision)
| Fact | Figure |
|---|---|
| Left on your current OpenRouter key today | USD 4.54 of a USD 5 limit (measured 21 Nov) |
| That key is shared | ContextCon and Cognizant use it too |
| Two December rounds, about 120 questions, three good models | About USD 12 [estimate] |
| Cap you set for a whole season | USD 100 |

Recommended: add USD 20 and give the bot its own key, so its spending is separate and cannot pass USD 20.
1. Open https://openrouter.ai/settings/credits and add USD 20. If that page does not open, use Credits in the account menu.
2. Open https://openrouter.ai/keys, create a key named `metaculus-bot`, and set its credit limit to 20.
3. Run this and paste the new key:

```
security add-generic-password -U -s metaculus-bot-openrouter-key -a "$USER" -w
```

If you would rather spend nothing in December, tell Claude "metaculus cheapest". The bot then uses the smallest models (about USD 0.50 for both rounds) and will forecast worse.

### 6. GitHub repository
1. Open https://github.com/new. Name: `metaculus-bot`. Do not add a README, licence or .gitignore.
2. Choose Public or Private.

| | Public (recommended) | Private |
|---|---|---|
| GitHub's charge for the scheduled runs | Free | The free plan covers about 2,000 minutes a month; the template's schedule needs more, so the bot would run hourly, not every 20 minutes |
| Extra credits from Metaculus | Open-source bots "have the potential to earn 2.5x more from performance grants" | Normal rate |
| Your profile | The code, the forecast record and the scores are visible from day one | Hidden until you open it |
| Risk | Others can copy the method | None |

3. In Terminal, run this and approve in the browser. It lets Claude upload the schedule files:

```
gh auth refresh -s workflow
```

4. Tell Claude: "metaculus go live". Claude uploads the code, copies the secrets from the Keychain into the repository's settings, runs the test on unscored questions, and shows you the result.

## Later
| When | What | Time |
|---|---|---|
| When credit requests reopen (expected December; Claude tells you the day) | Send the form again with the credits part, using the draft below. It is first come, first served. | 10 min |
| When Metaculus emails a key (check spam) | Tell Claude. Store it with the command in step 5.3; it replaces your own money. | 2 min |
| After a season, only if the bot wins money | Season survey, a description of the bot, tax form W-8BEN, bank details through Ramp, and a short call if Metaculus asks | 1 to 2 hours |

## Draft for the credits part of the form
The form must be sent by a person. It has a box for "A human is directly filling out this form using AI written content"; tick it if you use this draft.

| Question | Suggested answer |
|---|---|
| What type of request is this? | Initial funding |
| How many months are these credits for? | 4 |
| What models or providers do you think you will use? | OpenAI, Anthropic and Google through OpenRouter: one mid-priced model from each lab on every question |
| Do you plan to include any of the below in your development process? | Iterating on the bot throughout the tournament; Manual review of bot outputs; Iterating based on performance in MiniBench |
| What else do you plan to do? | Participate in MiniBench; Participate in the primary AI Forecasting Benchmark Tournament; Publish a blog article or similar; and an open-source box if you chose Public |
| How many bots do you plan to submit? | 1 |
| How much time do you plan to spend on the project? | About 20 hours to build, then 1 hour a week |
| Can we share the above description on Metaculus? | Yes |
| What is your estimated LLM credit need (in USD)? | 150 |
| Explain your estimation | About 950 questions in a season with MiniBench, at about USD 0.10 each for three mid-priced models, one base-rate call and one search call: USD 95. Plus testing. Conservative: 100, and I can fund part myself. |
| How critical are these LLM credits? | 4 |
| Profile URL | Your LinkedIn address |
| Please select all that are true | The boxes that are true on that day, plus the AI-written-content box |

Describe your bot idea (the form asks for 1 to 3 paragraphs):

```
The bot separates the outside view from the news. For every question one model first writes a base rate
from a reference class, without being shown any news. Only then is news retrieved (AskNews plus one
search-enabled call that lists dated facts), and each item gets an id.

Three models from three labs then answer. Each must start from the stored base rate and cite item ids
for any move away from it. Code, not a model, enforces this: an answer that moves 10 points or more
with no valid citation is pulled halfway back, and the final probability may leave the 3% to 97% range
only when the whole panel agrees and cites evidence. Answers are pooled in log-odds; numeric answers
are pooled as a mixture so that disagreement widens the range.

Every forecast is logged with its base rate, each model's raw answer and what the guards changed. When
questions resolve, the log shows whether the news step and each model beat the base rate alone. I will
publish that comparison at the end of the season.
```
