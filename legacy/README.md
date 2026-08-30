# Legacy

Retired code from earlier phases of the project. **Nothing in this folder runs, and nothing here
is deployed to the VPS.** It is kept deliberately.

| file | what it was |
|---|---|
| `casper_bot_production.py` | The original gold (XAU/USD) ORB bot, "Casper". Retired June 2026 after an honest retest returned a 19.8% win rate and profit factor 0.92 against a claimed 52%. |
| `CASPER_BOT_README.md` | Documentation for that bot. |
| `orb_bot.py` | The first live NY-open ORB engine, driven by two config files. |
| `nasbot.service`, `spxbot.service` | The two hardcoded systemd services that ran it, both sharing a single £10,000 demo account. Replaced July 2026 by the config-driven multi-account system in `apexalgo/`. |
| `config_nas.example.json`, `config_spx.example.json` | Sanitised configs for those retired bots. |
| `dashboard_api.py`, `casperdash.service`, `seed_dashboard.py` | The old dashboard and its seed script. |

## Why these are still here

The point of this repo is to be a truthful record, which means keeping the dead ends as well as
the working system. The gold bot in particular is worth keeping: it looked profitable, it was
believed, and building an honest backtest engine is what proved it was not. Deleting it would
remove the most instructive part of the story.

## A warning for anyone reading the VPS

`casper-bot.service` on the server points at `/root/casper_bot_production.py`, which does not
exist there — the file was removed when the bot was retired. The unit was fail-looping and has
been disabled. Stale `PAUSE_nas-orb` and `PAUSE_spx-orb` flag files from June 2026 may also still
be present.

**None of that means live trading is broken.** The live system is `apexalgo.service`, running
`/root/apexalgo/manager.py`. A reviewer looking only at the VPS has already once concluded the ORB
bot was down when it was in fact trading normally.

See `../docs/DEVELOPMENT_LOG.md` for the dated story of how each of these was built and retired.
