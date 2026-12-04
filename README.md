# ApexAlgo

![tests](https://github.com/PxlMarket/apexalgo/actions/workflows/tests.yml/badge.svg)

**Website:** [pxlmarket.github.io/apexalgo](https://pxlmarket.github.io/apexalgo/), the short version with an interactive look at the results.

**I tested 1,148 trading strategy hypotheses as honestly as I could. None of them survived.**

This is an automated trading system and the research process behind it, built by me, Charlie Rouse,
as a teenager, with an AI model as my coding partner. It runs live on Oanda demo accounts from a Linux VPS
and reports to a web dashboard. The interesting part is not the trading. It is how hard the system
tries not to fool itself, and the record of every time it did anyway.

> **Nothing in this repository makes money.** No strategy here has a validated edge. It trades demo
> accounts only. This is not financial advice. If you run any of it with real money, that is on you.

## The short version

| | |
|---|---|
| Hypotheses tested | **1,148**, every one counted, including the ones abandoned early |
| Survivors of the full validation funnel | **0** |
| Structurally different approaches tried | 6: technical signals, supply and demand zones, cross-sectional momentum, regime switching, institutional positioning (COT), crypto funding rates |
| Closest call | Crypto funding rates passed a pre-registered screen and a control, made PF 1.31 as a costed rule on Bitcoin, then scored a deflated Sharpe of **0.018** against a pass mark of 0.95 |
| Bugs found and fixed | 18, several of them in my own validation engine, some of which had been **inflating** results |
| Live | The last strategy (NAS100 opening-range breakout) was stopped on 4 December 2026 by a rule written before its results: profit factor 0.90 at 60 trades against a required 1.25 |

## Why it might be worth your time

- **The bugs.** Fills on the wrong side of their own stop made one strategy's profit factor 1.534
  instead of 1.096. A take-profit anchored to the wrong price ranged from 0.07R to 63R. A planted
  lookahead leak scored PF 2.231 against 2.233 for a genuine edge: **profit factor cannot tell a leak
  from a real edge.** All of it is written up in `docs/BACKTEST_LOG.md` and
  `docs/APEXALGO_PROJECT_LOG.md`, with the numbers before and after.
- **Pre-registration in git.** Since October, each hypothesis has had a pre-registration committed
  before its first real result (`docs/COT_PREREG.md`, `docs/FUNDING_PREREG.md`). The final funding
  check even states the result I expected before it ran (it landed inside the estimate). The commit
  history shows the order things happened in.
- **Every test tool is tested first.** Each one has to fail a no-edge market, pass a planted edge
  and catch a planted leak before it touches real data. That is what `apexalgo_research/tests/` is.
- **Trial counting.** Every hypothesis ever tried feeds a deflated Sharpe ratio, so the bar for "not
  luck" rises with every look. By the end, an edge like the funding one needed about 1,550 trades to
  pass. It had 176.

## How it fits together

```
apexalgo/                 the live system (runs on the VPS under systemd)
  manager.py              watches configs/, starts and stops one runner per strategy
  runner.py               one strategy on one Oanda sub-account, with the universal risk gates
  broker.py               Oanda v20 wrapper, scoped to a single account
  strategies/             strategy logic, version-controlled, never editable from the dashboard
  dashboard.py            Flask control panel behind HTTPS; reads local files, never talks to Oanda

apexalgo_research/        the validation funnel and every hypothesis test
  apexresearch/           engine, metrics (deflated Sharpe, clustering, bootstrap), funnel, features
  tests/                  15 suites, synthetic data only
  *_screen.py, funding_*  the pre-registered research phases

docs/                     the record
  FULL_RECORD.md          the long version of this page, in the order it happened
  BACKTEST_LOG.md         every strategy tested and why it failed
  APEXALGO_PROJECT_LOG.md technical log: systems, bugs, fixes, principles
  DEVELOPMENT_LOG.md      dated first-person build diary
  ROADMAP.md              what was planned, what happened, what comes next
  *_PREREG.md             pre-registrations
notebooks/, patches/, legacy/   the earlier backtest notebooks, engine patches, and retired bots
```

Separation that matters: the dashboard and wallpaper can only read files. They cannot place orders or
move money. Displayed drawdown uses closed trades so it matches the backtest; the kill switch uses live
account value. Strategy logic lives in git, not in anything editable from a web page.

## Run the tests

No API key, no data download. Python 3.12 or later.

```
git clone https://github.com/PxlMarket/apexalgo.git
cd apexalgo
pip install -r apexalgo_research/requirements.txt
python apexalgo_research/run_tests.py
```

About two minutes. Every suite prints the checks it made and ends in PASS or a list of failures.
The same thing runs on every push (the badge at the top).

## How I used AI

I built this with Claude (Anthropic) as a coding partner, and most of the code was written by it, not
typed by me. The most recent commits carry a `Co-Authored-By: Claude` line; earlier ones don't,
but the same is true of them. What I did:

- **Set the rules** the whole project runs on: honesty over hope, the holdout is looked at once,
  no live-only filters, never loosen a validated setting to force trades, every test tool proven
  on fake data first.
- **Ran it.** VPS, systemd units, HTTPS, deploys, the live accounts, incidents, and checking the
  broker's own records against what the bot thought had happened.
- **Made the decisions,** including stopping strategies, closing research phases on results I'd hoped
  would go the other way, and not reopening them.
- **Checked the AI's work** by testing it, and by having separate chats audit the docs against the
  code. That caught real errors, including mistakes the AI had made and stated confidently.

The handoff files in `docs/` are what I gave each new chat so it started from the real state of the
project rather than from memory.

## Feedback and contributions

Ideas and questions go in [Discussions](https://github.com/PxlMarket/apexalgo/discussions).
Issues and pull requests are welcome, especially from anyone who can find a flaw in the research
methods: a leak I missed, a statistic used wrongly, a test that would pass something it shouldn't.
That is more useful to me than a new strategy idea.

Nothing merged here deploys anywhere. The live system is deployed by hand from a private copy, and
any change to trading code is reviewed and tested before it gets near it.

## Licence

MIT. See `LICENSE`.
