#!/usr/bin/env python3
"""
ApexAlgo dashboard with auth + controls.

Read-only status view + login-protected controls: add / pause / stop / delete /
edit strategy configs. Writes config files that the manager picks up on its
next scan. Never touches Oanda directly.

  python3 dashboard.py            # serves on 0.0.0.0:8090

Password is set separately via dash_auth.py. Session secret is generated once
and stored next to the auth file.
"""
import os
import re
import json
import glob
import time
import secrets
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from functools import wraps

from flask import (Flask, jsonify, request, redirect, session,
                   render_template_string, abort)

import dash_auth
from strategy import available, get_strategy
# import all strategy modules so they register + expose their schemas
import importlib
_HERE = os.path.dirname(os.path.abspath(__file__))
for _f in glob.glob(os.path.join(_HERE, "strategies", "*.py")):
    _name = os.path.splitext(os.path.basename(_f))[0]
    if _name != "__init__":
        importlib.import_module(f"strategies.{_name}")

DATA_DIR = os.environ.get("APEXALGO_DATA", "/root/apexalgo/data")
CONFIGS_DIR = os.environ.get("APEXALGO_CONFIGS", "/root/apexalgo/configs")
PORT = int(os.environ.get("APEXALGO_DASH_PORT", "8090"))
TOKEN_FILE = os.environ.get("APEXALGO_TOKEN_FILE", "/root/config_nas.json")
SECRET_FILE = os.environ.get("APEXALGO_SECRET_FILE", "/root/apexalgo/dash_secret")

app = Flask(__name__)

# stable session secret across restarts
if os.path.exists(SECRET_FILE):
    app.secret_key = open(SECRET_FILE).read().strip()
else:
    app.secret_key = secrets.token_hex(32)
    try:
        open(SECRET_FILE, "w").write(app.secret_key)
        os.chmod(SECRET_FILE, 0o600)
    except Exception:
        pass

# Wall key: a long random token that lets the read-only wallpaper view load
# without a login (so a desktop wallpaper app can show it). Stored in a file.
WALL_KEY_FILE = os.environ.get("APEXALGO_WALL_KEY_FILE", "/root/apexalgo/wall_key")
if os.path.exists(WALL_KEY_FILE):
    WALL_KEY = open(WALL_KEY_FILE).read().strip()
else:
    WALL_KEY = secrets.token_urlsafe(24)
    try:
        open(WALL_KEY_FILE, "w").write(WALL_KEY)
        os.chmod(WALL_KEY_FILE, 0o600)
    except Exception:
        pass

# ---- price ticker (Twelve Data) --------------------------------------------
# Cosmetic-only: powers the wall's bottom ticker. NOT part of the trading path.
# Key kept server-side (env or gitignored file), never exposed to the browser.
# Free tier = 8 API credits/min; each symbol = 1 credit, so keep this list <= 8
# per fetch. (label shown on the wall, Twelve Data symbol used for the lookup)
TICKER_SYMBOLS = [
    ("AAPL", "AAPL"), ("MSFT", "MSFT"), ("NVDA", "NVDA"),
    ("AMZN", "AMZN"), ("META", "META"),
    # ETF proxies for the indices you trade (NDX/SPX/DJI are gated on the
    # Twelve Data free tier). QQQ~Nasdaq-100, SPY~S&P 500, DIA~Dow. Their %
    # moves track the indices; prices are the ETF prices, not index levels.
    ("QQQ", "QQQ"), ("SPY", "SPY"), ("DIA", "DIA"),
]
TICKER_TTL = 120  # seconds; one fetch per 2 min keeps free-tier usage in budget
TWELVEDATA_KEY_FILE = os.environ.get(
    "APEXALGO_TWELVEDATA_KEY_FILE", "/root/apexalgo/twelvedata_key")
TWELVEDATA_KEY = os.environ.get("APEXALGO_TWELVEDATA_KEY", "")
if not TWELVEDATA_KEY and os.path.exists(TWELVEDATA_KEY_FILE):
    TWELVEDATA_KEY = open(TWELVEDATA_KEY_FILE).read().strip()

_ticker_cache = {"ts": 0.0, "quotes": []}


def _fetch_twelvedata():
    """Fetch quotes from Twelve Data. Returns [] if no key / on any problem."""
    if not TWELVEDATA_KEY:
        return []
    syms = ",".join(td for _, td in TICKER_SYMBOLS)
    url = "https://api.twelvedata.com/quote?" + urllib.parse.urlencode(
        {"symbol": syms, "apikey": TWELVEDATA_KEY, "dp": 2})
    req = urllib.request.Request(url, headers={"User-Agent": "apexalgo-wall"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        raw = json.loads(resp.read().decode())
    if not isinstance(raw, dict):
        return []
    out = []
    for label, td in TICKER_SYMBOLS:
        q = raw.get(td)
        # a single-symbol response comes back flat (not keyed by symbol)
        if q is None and raw.get("symbol") == td:
            q = raw
        if not isinstance(q, dict):
            continue
        price = q.get("close")
        if price is None:
            continue
        pct = q.get("percent_change")
        try:
            out.append({
                "symbol": label,
                "price": round(float(price), 2),
                "change_pct": round(float(pct), 2) if pct is not None else None,
            })
        except (TypeError, ValueError):
            continue
    return out


def get_ticker_quotes():
    """Cached quotes. Serves cache within TTL; serves stale cache on fetch error."""
    now = time.time()
    if _ticker_cache["quotes"] and now - _ticker_cache["ts"] < TICKER_TTL:
        return _ticker_cache["quotes"]
    try:
        quotes = _fetch_twelvedata()
    except Exception:
        return _ticker_cache["quotes"]
    if quotes:
        _ticker_cache["quotes"] = quotes
        _ticker_cache["ts"] = now
    return quotes or _ticker_cache["quotes"]


NAME_RE = re.compile(r"^[a-z0-9\-]+$")


def login_required(f):
    @wraps(f)
    def wrap(*a, **k):
        if not session.get("authed"):
            if request.path.startswith("/api/"):
                abort(401)
            return redirect("/login")
        return f(*a, **k)
    return wrap


# ---------- data helpers ----------
def read_statuses():
    out = {}
    for path in glob.glob(os.path.join(DATA_DIR, "status_*.json")):
        try:
            s = json.load(open(path))
            lc = s.get("last_check")
            if lc:
                dt = datetime.fromisoformat(lc)
                s["stale_seconds"] = int((datetime.now(timezone.utc) - dt).total_seconds())
            out[s["name"]] = s
        except Exception:
            continue
    return out


def read_configs():
    out = {}
    for path in glob.glob(os.path.join(CONFIGS_DIR, "*.json")):
        try:
            c = json.load(open(path))
            c["_file"] = os.path.basename(path)
            out[c["name"]] = c
        except Exception:
            continue
    return out




def _baseline_equity(name, default=10000.0):
    """The strategy's OWN starting equity, for percentage stats.

    This is the same field runner.py reads for its drawdown kill switch, so the
    displayed percentages and the kill switch agree on what 100% means.

    Resolved through read_configs(), which keys on the "name" FIELD INSIDE each
    config file. It deliberately does NOT use config_path(), because the config
    FILENAMES do not match the strategy names on this deployment: nas.json holds
    "name": "nas-orb". An earlier version of this function used config_path(),
    silently found nothing, and fell back to the default, which is how the
    original bug survived its own fix on 18 September 2026.

    Only `baseline_equity` is used here. Nothing else from the config is read and
    nothing from it reaches the browser.

    Every fallback LOGS. A silent fallback is what hid this for weeks: the
    absolute figures stay correct, so nothing looks broken, and only the
    percentages quietly lie.
    """
    try:
        cfg = read_configs().get(name)
        if cfg is None:
            app.logger.warning(
                "baseline_equity: no config with name=%r found in %s. Falling "
                "back to %s, so percentages for this strategy WILL BE WRONG.",
                name, CONFIGS_DIR, default)
            return default
        if "baseline_equity" not in cfg:
            app.logger.warning(
                "baseline_equity: config %s has no baseline_equity field. "
                "Falling back to %s, so percentages WILL BE WRONG.",
                cfg.get("_file", name), default)
            return default
        v = float(cfg["baseline_equity"])
        if v <= 0:
            app.logger.warning(
                "baseline_equity for %r is %s, which is not usable. Falling "
                "back to %s.", name, v, default)
            return default
        return v
    except Exception as e:
        app.logger.warning(
            "baseline_equity for %r failed (%s). Falling back to %s, so "
            "percentages WILL BE WRONG.", name, e, default)
        return default


def compute_stats(name):
    """Build FXBlue-style stats from tradelog_<name>.csv. Returns dict or None."""
    import csv as _csv
    path = os.path.join(DATA_DIR, f"tradelog_{name}.csv")
    if not os.path.exists(path):
        return None
    rows = []
    try:
        for r in _csv.DictReader(open(path)):
            try:
                rows.append({
                    "date": r["date"], "direction": r["direction"],
                    "entry": float(r["entry"]), "exit": float(r["exit"]),
                    "units": float(r["units"]), "pnl": float(r["pnl"]),
                    "result": r["result"],
                })
            except (ValueError, KeyError):
                continue
    except Exception:
        return None
    if not rows:
        return {"trades": 0}

    pnls = [r["pnl"] for r in rows]
    wins = [r for r in rows if r["pnl"] >= 0]
    losses = [r for r in rows if r["pnl"] < 0]
    longs = [r for r in rows if r["direction"] == "LONG"]
    shorts = [r for r in rows if r["direction"] == "SHORT"]
    longs_won = [r for r in longs if r["pnl"] >= 0]
    shorts_won = [r for r in shorts if r["pnl"] >= 0]
    gross_win = sum(r["pnl"] for r in wins)
    gross_loss = abs(sum(r["pnl"] for r in losses))
    total = sum(pnls)

    # Equity curve from the strategy's OWN baseline, read from its config.
    #
    # This was hardcoded to 10000.0, which is runner.py's default for an
    # UNCONFIGURED strategy and has nothing to do with a real account. On the
    # ~GBP 1,947 nas-orb account it understated gain_pct, max_drawdown and every
    # monthly percentage by a factor of five: 0.8% displayed against 4.30%
    # actual, and -0.68% gain against -3.48%. Absolute figures were always
    # correct; only the percentages were wrong. Found 17 September 2026.
    #
    # The kill switch was NOT affected: runner.py reads baseline_equity from the
    # config already, and the configs set it correctly (1947.06 / 2000.36 /
    # 2029.60). This was a display defect only.
    base = _baseline_equity(name)
    eq = [base]
    for p in pnls:
        eq.append(eq[-1] + p)
    peak = eq[0]
    max_dd = 0.0
    for v in eq:
        if v > peak:
            peak = v
        dd = (peak - v) / peak * 100 if peak else 0
        if dd > max_dd:
            max_dd = dd

    # current streak
    streak = 0
    if rows:
        last = rows[-1]["pnl"] >= 0
        for r in reversed(rows):
            if (r["pnl"] >= 0) == last:
                streak += 1
            else:
                break
        streak = streak if last else -streak

    # monthly gain %
    monthly = {}
    run = base
    for r in rows:
        mo = r["date"][:7]
        monthly.setdefault(mo, {"start": run, "pnl": 0.0})
        monthly[mo]["pnl"] += r["pnl"]
        run += r["pnl"]
    monthly_pct = []
    for mo in sorted(monthly):
        m = monthly[mo]
        pct = (m["pnl"] / m["start"] * 100) if m["start"] else 0
        monthly_pct.append({"month": mo, "pct": round(pct, 2), "pnl": round(m["pnl"], 2)})

    return {
        "trades": len(rows),
        "total_pnl": round(total, 2),
        "gain_pct": round(total / base * 100, 2),
        "win_rate": round(len(wins) / len(rows) * 100, 1),
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss else None,
        "expectancy": round(total / len(rows), 2),
        "avg_win": round(gross_win / len(wins), 2) if wins else 0,
        "avg_loss": round(-gross_loss / len(losses), 2) if losses else 0,
        "best": round(max(pnls), 2),
        "worst": round(min(pnls), 2),
        "longs": len(longs), "longs_won": len(longs_won),
        "shorts": len(shorts), "shorts_won": len(shorts_won),
        "long_wr": round(len(longs_won) / len(longs) * 100, 0) if longs else 0,
        "short_wr": round(len(shorts_won) / len(shorts) * 100, 0) if shorts else 0,
        "max_drawdown": round(max_dd, 1),
        "streak": streak,
        "equity": [round(x, 2) for x in eq],
        "monthly": monthly_pct,
        "recent": list(reversed(rows[-25:])),
    }


def resolve_config_path(name):
    """The file a strategy's config ACTUALLY lives in, or where a new one goes.

    config_path() assumes the filename equals the strategy name. That is NOT
    true on this deployment: `nas.json` holds `"name": "nas-orb"`. So
    `config_path("nas-orb")` points at a file that does not exist, and every
    route that checked `os.path.exists(config_path(name))` was broken:

      /api/enable, /api/disable, /api/delete   -> abort(404) on every strategy
      /api/save                                -> `editing` was always False,
          so editing an existing strategy wrote a SECOND file (nas-orb.json
          beside nas.json) with the same "name". read_configs() would load
          both and glob order would silently decide which one won, while the
          manager watches that directory.

    Resolution is by the `name` FIELD INSIDE each config, which is the same
    mapping read_configs() and the rest of the dashboard already use. Falls
    back to config_path() only when no existing config claims that name, which
    is the genuinely-new case. Fixed 23 September 2026.
    """
    cfg = read_configs().get(name)
    if cfg and cfg.get("_file"):
        return os.path.join(CONFIGS_DIR, cfg["_file"])
    return config_path(name)


def config_path(name):
    return os.path.join(CONFIGS_DIR, f"{name}.json")


def get_token():
    try:
        return json.load(open(TOKEN_FILE))["oanda_token"]
    except Exception:
        return ""


def pause_file(name):
    return os.path.join(DATA_DIR, f"PAUSE_{name}")


def has_open_trade(name):
    try:
        s = json.load(open(os.path.join(DATA_DIR, f"status_{name}.json")))
        return bool(s.get("open_trade"))
    except Exception:
        return False


# ---------- schema for the add/edit form ----------
def strategy_schemas():
    out = {}
    for t in available():
        cls = get_strategy(t)
        out[t] = [{"key": k, "label": lbl, "type": typ, "default": dflt}
                  for (k, lbl, typ, dflt) in getattr(cls, "param_schema", [])]
    return out


# ---------- routes: auth ----------
LOGIN_PAGE = r"""
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>ApexAlgo login</title>
<style>
:root{--bg:#121214;--card:#1A1A1D;--text:#EDEDEF;--mut:#6C6C74;--red:#FF5C5C;}
*{box-sizing:border-box}html{color-scheme:dark}
body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:var(--bg);
color:var(--text);font:400 13px/1.45 'Helvetica Neue',Helvetica,Arial,sans-serif}
form{background:var(--card);border:1px solid rgba(255,255,255,.08);border-radius:12px;padding:26px;width:270px;
box-shadow:0 24px 60px rgba(0,0,0,.5)}
h1{margin:0 0 18px;font:600 15px 'Helvetica Neue',Helvetica,Arial,sans-serif}
h1 .sub{color:var(--mut);font-weight:400}
input{width:100%;box-sizing:border-box;padding:9px 11px;margin-bottom:12px;background:var(--bg);
border:1px solid rgba(255,255,255,.1);border-radius:8px;color:var(--text);
font:400 13px 'Helvetica Neue',Helvetica,Arial,sans-serif;outline:none}
input:focus{border-color:rgba(255,255,255,.32)}
button{width:100%;padding:9px;background:var(--text);border:1px solid var(--text);border-radius:8px;
color:var(--bg);font:600 12.5px 'Helvetica Neue',Helvetica,Arial,sans-serif;cursor:pointer}
button:hover{background:#fff}.err{color:var(--red);font-size:12px;margin-bottom:10px}
</style></head><body>
<form method="post"><h1>ApexAlgo <span class="sub">login</span></h1>
{% if error %}<div class="err">{{error}}</div>{% endif %}
<input type="password" name="password" placeholder="Password" autofocus>
<button>Log in</button></form>
</body></html>
"""


@app.route("/login", methods=["GET", "POST"])
def login():
    if not dash_auth.is_configured():
        return "No password set. Run dash_auth.py first.", 500
    error = None
    if request.method == "POST":
        if dash_auth.check_password(request.form.get("password", "")):
            session["authed"] = True
            session.permanent = True
            return redirect("/")
        error = "Wrong password"
    return render_template_string(LOGIN_PAGE, error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")


# ---------- routes: read ----------
@app.route("/api/status")
@login_required
def api_status():
    statuses = read_statuses()
    configs = read_configs()
    merged = []
    for name, cfg in configs.items():
        s = statuses.get(name, {})
        _st = compute_stats(name)
        _dd = _st["max_drawdown"] if (_st and _st.get("trades")) else 0
        merged.append({
            "name": name, "instrument": cfg.get("instrument"),
            "account_id": cfg.get("account_id"),
            "strategy_type": cfg.get("strategy_type"),
            "risk_pct": cfg.get("risk_pct"), "enabled": cfg.get("enabled", False),
            "params": cfg.get("params", {}),
            "connected": s.get("connected"), "balance": s.get("balance"),
            "daily_pnl": s.get("daily_pnl"), "cumulative_pnl": s.get("cumulative_pnl"),
            "max_drawdown_pct": _dd,
            "open_trade": s.get("open_trade"), "killed": s.get("killed"),
            "unrealized_pnl": s.get("unrealized_pnl", 0),
            "paused": os.path.exists(pause_file(name)),
            "stale_seconds": s.get("stale_seconds"),
        })
    return jsonify({"strategies": sorted(merged, key=lambda x: x["name"]),
                    "schemas": strategy_schemas(),
                    "accounts_hint": "101-004-XXXXXXXX-00X"})


# ---------- routes: controls ----------
@app.route("/api/pause/<name>", methods=["POST"])
@login_required
def api_pause(name):
    if name not in read_configs():
        abort(404)
    open(pause_file(name), "w").write("paused")
    return jsonify({"ok": True})


@app.route("/api/unpause/<name>", methods=["POST"])
@login_required
def api_unpause(name):
    p = pause_file(name)
    if os.path.exists(p):
        os.remove(p)
    return jsonify({"ok": True})


@app.route("/api/enable/<name>", methods=["POST"])
@login_required
def api_enable(name):
    return _set_enabled(name, True)


@app.route("/api/disable/<name>", methods=["POST"])
@login_required
def api_disable(name):
    return _set_enabled(name, False)


def _set_enabled(name, val):
    p = resolve_config_path(name)
    if not os.path.exists(p):
        abort(404)
    if val is False and has_open_trade(name):
        return jsonify({"ok": False, "error": "Trade open, cannot stop now."}), 409
    c = json.load(open(p))
    c["enabled"] = val
    json.dump(c, open(p, "w"), indent=2)
    return jsonify({"ok": True})


@app.route("/api/delete/<name>", methods=["POST"])
@login_required
def api_delete(name):
    p = resolve_config_path(name)
    if not os.path.exists(p):
        abort(404)
    if has_open_trade(name):
        return jsonify({"ok": False, "error": "Trade open, cannot delete now."}), 409
    os.remove(p)
    return jsonify({"ok": True})


@app.route("/api/save", methods=["POST"])
@login_required
def api_save():
    """Create or edit a config. Edits blocked while a trade is open."""
    d = request.get_json(force=True)
    name = (d.get("name") or "").strip().lower()
    if not NAME_RE.match(name):
        return jsonify({"ok": False, "error": "Name: lowercase letters, numbers, hyphens only."}), 400

    editing = os.path.exists(resolve_config_path(name))
    if editing and has_open_trade(name):
        return jsonify({"ok": False, "error": "Trade open, cannot edit now."}), 409

    stype = d.get("strategy_type")
    if stype not in available():
        return jsonify({"ok": False, "error": f"Unknown strategy type '{stype}'."}), 400

    try:
        cfg = {
            "name": name,
            "strategy_type": stype,
            "instrument": d["instrument"].strip(),
            "account_id": d["account_id"].strip(),
            "oanda_token": get_token(),
            "oanda_practice": True,
            "risk_pct": float(d["risk_pct"]),
            "enabled": bool(d.get("enabled", False)),
            "max_daily_loss_pct": float(d.get("max_daily_loss_pct", 0.04)),
            "max_drawdown_pct": float(d.get("max_drawdown_pct", 0.30)),
            "baseline_equity": float(d.get("baseline_equity", 10000.0)),
            "discord_webhook_url": d.get("discord_webhook_url") or None,
            "params": d.get("params", {}),
        }
    except (KeyError, ValueError, TypeError) as e:
        return jsonify({"ok": False, "error": f"Bad field: {e}"}), 400

    # coerce params per schema
    schema = {s["key"]: s for s in strategy_schemas().get(stype, [])}
    clean = {}
    for k, v in cfg["params"].items():
        if k not in schema:
            continue
        t = schema[k]["type"]
        if v == "" or v is None:
            clean[k] = None
            continue
        try:
            clean[k] = {"float": float, "int": int, "bool": bool, "str": str}[t](v)
        except (ValueError, TypeError):
            return jsonify({"ok": False, "error": f"Param {k} must be {t}."}), 400
    cfg["params"] = clean

    # Write back to the file this config CAME FROM, not to <name>.json.
    # Writing to config_path() here is what would have created a duplicate.
    json.dump(cfg, open(resolve_config_path(name), "w"), indent=2)
    return jsonify({"ok": True})


# ---------- main page ----------
PAGE = r"""
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ApexAlgo</title>
<style>
:root{
  --bg:#121214; --card:#1A1A1D; --card-hover:#1D1D21;
  --text:#EDEDEF; --val:#D2D2D7; --dim:#9A9AA2; --mut:#6C6C74;
  --hair:rgba(255,255,255,.07);
  --green:#3ECF8E; --red:#FF5C5C; --amber:#D7A63F; --gray:#8D8D95; --orange:#F08B5F;
}
*{box-sizing:border-box}
html{color-scheme:dark}
body{margin:0;padding:20px 22px 40px;background:var(--bg);color:var(--text);
  font:400 13px/1.45 'Helvetica Neue',Helvetica,Arial,sans-serif}
a{color:var(--val);text-decoration:none}
a:hover{color:var(--text)}

/* ---- header ---- */
.top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;padding:2px 2px 18px}
h1{margin:0;font:600 15px 'Helvetica Neue',Helvetica,Arial,sans-serif;letter-spacing:-.01em}
h1 .sub{color:var(--mut);font-weight:400}
.hbtns{display:flex;gap:8px}
.btn{cursor:pointer;font:500 12.5px 'Helvetica Neue',Helvetica,Arial,sans-serif;padding:7px 14px;border-radius:8px}
.btn-primary{font-weight:600;background:var(--text);border:1px solid var(--text);color:var(--bg)}
.btn-primary:hover{background:#fff}
.btn-ghost{background:transparent;border:1px solid rgba(255,255,255,.14);color:var(--dim)}
.btn-ghost:hover{color:var(--text);border-color:rgba(255,255,255,.28)}
.demonote{margin:-6px 2px 14px;font-size:11px;color:var(--mut)}

/* ---- grid + cards ---- */
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:12px}
.card{background:var(--card);border-radius:10px;padding:16px 18px 10px;transition:background .12s}
.card:hover{background:var(--card-hover)}
.chead{display:flex;align-items:center;gap:8px;margin-bottom:13px}
.dot{width:7px;height:7px;border-radius:50%;flex:none}
.name{font:500 14px 'Helvetica Neue',Helvetica,Arial,sans-serif;color:var(--text)}
.name:hover{text-decoration:underline;color:var(--text)}
.cstatus{margin-left:auto;font-size:11px}
.daily{font:300 26px 'Helvetica Neue',Helvetica,Arial,sans-serif;letter-spacing:-.02em;line-height:1;font-variant-numeric:tabular-nums}
.dlabel{font-size:10px;letter-spacing:.12em;text-transform:uppercase;color:var(--mut);margin:5px 0 13px}
.kv{display:grid;grid-template-columns:1fr 1fr;gap:7px 18px;padding:12px 0;border-top:1px solid var(--hair)}
.cell{display:flex;justify-content:space-between;align-items:baseline;gap:8px}
.cell .k{font-size:11px;color:var(--mut)}
.cell .v{font-size:12px;color:var(--val);font-variant-numeric:tabular-nums;text-align:right}
.acct{display:flex;justify-content:space-between;align-items:baseline;gap:8px;border-top:1px solid var(--hair);padding:9px 0;font-size:10.5px;color:var(--mut)}
.acct .mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
.cactions{display:flex;align-items:center;gap:2px;border-top:1px solid var(--hair);padding-top:6px}
.abtn{cursor:pointer;font:500 12px 'Helvetica Neue',Helvetica,Arial,sans-serif;padding:6px 9px;background:none;border:0;color:var(--dim);border-radius:6px}
.abtn:hover{background:rgba(255,255,255,.06);color:var(--text)}
.abtn-danger{color:rgba(255,92,92,.85)}
.abtn-danger:hover{background:rgba(255,92,92,.08);color:var(--red)}
.upd{margin-left:auto;font-size:10.5px;color:var(--mut)}
.pos{color:var(--green)}
.neg{color:var(--red)}
.muted{color:var(--mut)}

/* ---- "+" slots ---- */
.slot{border:1px dashed rgba(255,255,255,.14);border-radius:10px;display:flex;flex-direction:column;
  align-items:center;justify-content:center;gap:6px;min-height:200px;cursor:pointer;transition:border-color .12s,background .12s}
.slot:hover{border-color:rgba(255,255,255,.3)}
.slot.drag{border-color:var(--green);background:rgba(62,207,142,.05)}
.slot .plus{font:200 30px 'Helvetica Neue',Helvetica,Arial,sans-serif;color:var(--mut);line-height:1}
.slot .s1{font:500 12px 'Helvetica Neue',Helvetica,Arial,sans-serif;color:var(--dim)}
.slot .s2{font-size:10.5px;color:var(--mut)}
.slot-min .plus{color:#4E4E55}

/* ---- modal ---- */
.modal{position:fixed;inset:0;background:rgba(9,9,11,.7);display:none;align-items:center;justify-content:center;padding:16px;z-index:10}
.modal.show{display:flex}
.mcard{background:var(--card);border:1px solid rgba(255,255,255,.08);border-radius:12px;padding:22px 24px;
  width:100%;max-width:432px;max-height:92vh;overflow:auto;box-shadow:0 24px 60px rgba(0,0,0,.5)}
.mcard h2{margin:0 0 16px;font:500 15px 'Helvetica Neue',Helvetica,Arial,sans-serif}
.field{display:block;margin-bottom:12px}
.field .fl{display:block;font-size:11px;color:var(--mut);margin-bottom:5px}
.field input,.field select{width:100%;padding:9px 11px;background:var(--bg);border:1px solid rgba(255,255,255,.1);
  border-radius:8px;color:var(--text);font:400 13px 'Helvetica Neue',Helvetica,Arial,sans-serif;outline:none}
.field input:focus,.field select:focus{border-color:rgba(255,255,255,.32)}
.field input:disabled{opacity:.45}
.frow{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.fsect{border-top:1px solid var(--hair);padding-top:12px}
.fsect .fcap{font-size:10px;letter-spacing:.12em;text-transform:uppercase;color:var(--mut);margin-bottom:10px}
.fcheck{display:flex;align-items:center;gap:8px;margin:2px 0 16px;cursor:pointer;font-size:12.5px;color:var(--val)}
.fcheck input{width:15px;height:15px;accent-color:var(--green);margin:0}
.ferr{color:var(--red);font-size:11.5px;margin:0 0 10px;min-height:0}
.fbtns{display:flex;gap:8px;justify-content:flex-end;border-top:1px solid var(--hair);padding-top:14px}

@media (max-width:640px){
  body{padding:14px 14px 32px}
  .card{padding:15px 16px 9px}
  .slot{min-height:120px}
}
</style>
</head>
<body>

<div class="top">
  <h1>ApexAlgo <span class="sub">strategies</span></h1>
  <div class="hbtns">
    <button class="btn btn-primary" onclick="openAdd()">+ Add strategy</button>
    <button class="btn btn-ghost" onclick="location='/logout'">Log out</button>
  </div>
</div>
<div class="grid" id="grid"></div>

<div class="modal" id="modal">
  <div class="mcard">
    <h2 id="ftitle">Add strategy</h2>
    <label class="field"><span class="fl">Name (lowercase, hyphens)</span><input id="f_name" placeholder="ftse-orb"></label>
    <div class="frow" style="margin-bottom:12px">
      <label class="field" style="margin:0"><span class="fl">Strategy type</span><select id="f_type" onchange="renderParams()"><option value="orb">orb</option></select></label>
      <label class="field" style="margin:0"><span class="fl">Instrument</span><input id="f_instrument" placeholder="NAS100_USD"></label>
    </div>
    <label class="field"><span class="fl">Account ID</span><input id="f_account" placeholder="101-004-XXXXXXXX-002"></label>
    <div class="frow" style="margin-bottom:12px">
      <label class="field" style="margin:0"><span class="fl">Risk % (0.0075 = 0.75%)</span><input id="f_risk" placeholder="0.0075"></label>
      <label class="field" style="margin:0"><span class="fl">Max daily loss %</span><input id="f_dailyloss" placeholder="0.04"></label>
    </div>
    <div class="frow" style="margin-bottom:14px">
      <label class="field" style="margin:0"><span class="fl">Max drawdown % (kill)</span><input id="f_dd" placeholder="0.30"></label>
      <label class="field" style="margin:0"><span class="fl">Baseline equity</span><input id="f_baseline" placeholder="10000"></label>
    </div>
    <div class="fsect">
      <div class="fcap" id="pcap">parameters</div>
      <div id="paramfields"></div>
    </div>
    <label class="fcheck"><input type="checkbox" id="f_enabled"> Enabled</label>
    <div class="ferr" id="ferr"></div>
    <div class="fbtns">
      <button class="btn btn-ghost" onclick="closeModal()">Cancel</button>
      <button class="btn btn-primary" onclick="save()">Save</button>
    </div>
  </div>
</div>

<script>
/* ================= state ================= */
let SCHEMAS = {}, EDIT = null, STRATS = [];

/* ================= helpers ================= */
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmtPnl = v => { v = v || 0; return v === 0 ? '£0.00' : (v > 0 ? '+£' : '−£') + Math.abs(v).toLocaleString('en-GB', {minimumFractionDigits:2, maximumFractionDigits:2}); };
const pnlCls = v => (v || 0) < 0 ? 'neg' : 'pos';
const fmtBal = v => v == null ? '—' : '£' + (+v).toLocaleString('en-GB', {maximumFractionDigits:2});
const fmtAgo = s => s == null ? 'never' : s < 120 ? s + 's ago' : s < 7200 ? Math.round(s/60) + 'm ago' : Math.round(s/3600) + 'h ago';

/* status: same precedence as before */
const STATUS = {
  running:      {c:'var(--green)'},
  paused:       {c:'var(--amber)'},
  stopped:      {c:'var(--gray)'},
  killed:       {c:'var(--red)'},
  disconnected: {c:'var(--orange)'},
  stale:        {c:'var(--red)'},
};
function statusOf(s){
  if (!s.enabled) return 'stopped';
  if (s.killed) return 'killed';
  if (s.paused) return 'paused';
  if (s.connected === false) return 'disconnected';
  if (s.stale_seconds != null && s.stale_seconds > 120) return 'stale';
  return 'running';
}

/* ================= data ================= */
async function load(){
  let d;
  try {
    const r = await fetch('/api/status');
    if (r.status === 401) { if(window.POLL) clearInterval(window.POLL); window.location.replace('/login'); return; }
    if (!r.ok) throw new Error(r.status);
    d = await r.json();
  } catch (e) {
    $('grid').innerHTML = '<div class="muted">Could not reach /api/status.</div>'; return;
  }
  SCHEMAS = d.schemas || {};
  const sel = $('f_type'), cur = sel.value; sel.innerHTML = '';
  for (const t in SCHEMAS) { const o = document.createElement('option'); o.value = t; o.textContent = t; sel.appendChild(o); }
  if (cur && SCHEMAS[cur]) sel.value = cur;
  STRATS = d.strategies || [];
  renderGrid();
}

/* ================= grid ================= */
function card(s, i){
  const st = statusOf(s), c = STATUS[st].c;
  const pnl = s.daily_pnl || 0, cum = s.cumulative_pnl || 0, unr = s.unrealized_pnl || 0;
  const ot = s.open_trade;
  const posTxt = ot ? `${ot.direction} ${ot.units}u @ ${(+ot.entry).toFixed(2)}` : 'flat';
  const posCls = ot ? (ot.direction === 'SHORT' ? 'neg' : 'pos') : '';
  return `<div class="card">
    <div class="chead">
      <span class="dot" style="background:${c}"></span>
      <a class="name" href="/strategy/${encodeURIComponent(s.name)}">${esc(s.name)}</a>
      <span class="cstatus" style="color:${c}">${st}</span>
    </div>
    <div class="daily ${pnlCls(pnl)}">${fmtPnl(pnl)}</div>
    <div class="dlabel">daily P&amp;L</div>
    <div class="kv">
      <div class="cell"><span class="k">unrealized</span><span class="v ${pnlCls(unr)}">${fmtPnl(unr)}</span></div>
      <div class="cell"><span class="k">balance</span><span class="v">${fmtBal(s.balance)}</span></div>
      <div class="cell"><span class="k">total P&amp;L</span><span class="v ${pnlCls(cum)}">${fmtPnl(cum)}</span></div>
      <div class="cell"><span class="k">max DD</span><span class="v">${(s.max_drawdown_pct || 0).toFixed(1)}%</span></div>
      <div class="cell"><span class="k">risk</span><span class="v">${(s.risk_pct * 100).toFixed(2)}%</span></div>
      <div class="cell"><span class="k">type</span><span class="v">${esc(s.strategy_type)}</span></div>
      <div class="cell"><span class="k">instrument</span><span class="v">${esc(s.instrument)}</span></div>
      <div class="cell"><span class="k">position</span><span class="v ${posCls}">${esc(posTxt)}</span></div>
    </div>
    <div class="acct"><span>account</span><span class="mono">${esc(s.account_id)}</span></div>
    <div class="cactions">
      ${s.enabled
        ? `<button class="abtn" onclick="cardAct('disable',${i})">Stop</button>`
        : `<button class="abtn" onclick="cardAct('enable',${i})">Start</button>`}
      ${s.paused
        ? `<button class="abtn" onclick="cardAct('unpause',${i})">Unpause</button>`
        : `<button class="abtn" onclick="cardAct('pause',${i})">Pause</button>`}
      <button class="abtn" onclick="openEditIdx(${i})">Edit</button>
      <button class="abtn abtn-danger" onclick="delIdx(${i})">Delete</button>
      <span class="upd">${fmtAgo(s.stale_seconds)}</span>
    </div>
  </div>`;
}

function renderGrid(){
  const g = $('grid');
  g.innerHTML = STRATS.length ? STRATS.map(card).join('') : '<div class="muted" style="align-self:center">No strategies yet.</div>';
  addSlots(g);
}

/* ---- "+" slots: fill the rest of the last grid row (min 1) ---- */
function addSlots(g){
  const cols = getComputedStyle(g).gridTemplateColumns.split(' ').length || 1;
  const n = STRATS.length;
  const count = (n % cols === 0) ? 1 : cols - (n % cols);
  for (let i = 0; i < count; i++){
    const d = document.createElement('div');
    d.className = 'slot' + (i ? ' slot-min' : '');
    d.innerHTML = i ? '<span class="plus">+</span>'
      : '<span class="plus">+</span><span class="s1">add strategy</span><span class="s2">click or drop a config</span>';
    d.onclick = openAdd;
    d.ondragover = e => { e.preventDefault(); d.classList.add('drag'); };
    d.ondragleave = () => d.classList.remove('drag');
    d.ondrop = e => { e.preventDefault(); d.classList.remove('drag'); const f = e.dataTransfer.files[0]; if (f) importConfig(f); };
    g.appendChild(d);
  }
}
let rsT; window.addEventListener('resize', () => { clearTimeout(rsT); rsT = setTimeout(renderGrid, 150); });

/* drop a JSON config -> prefill the Add form (user reviews, then Save) */
async function importConfig(file){
  openAdd();
  try {
    const cfg = JSON.parse(await file.text());
    if (cfg.name != null) $('f_name').value = cfg.name;
    if (cfg.strategy_type && SCHEMAS[cfg.strategy_type]) $('f_type').value = cfg.strategy_type;
    renderParams(cfg.params || null);
    if (cfg.instrument != null) $('f_instrument').value = cfg.instrument;
    if (cfg.account_id != null) $('f_account').value = cfg.account_id;
    if (cfg.risk_pct != null) $('f_risk').value = cfg.risk_pct;
    if (cfg.max_daily_loss_pct != null) $('f_dailyloss').value = cfg.max_daily_loss_pct;
    if (cfg.max_drawdown_pct != null) $('f_dd').value = cfg.max_drawdown_pct;
    if (cfg.baseline_equity != null) $('f_baseline').value = cfg.baseline_equity;
    if (cfg.enabled != null) $('f_enabled').checked = !!cfg.enabled;
  } catch (err) {
    $('ferr').textContent = 'Could not read config: ' + err.message;
  }
}

/* ================= modal (same field ids + save contract as before) ================= */
function renderParams(pre){
  const t = $('f_type').value, box = $('paramfields');
  $('pcap').textContent = t ? t + ' parameters' : 'parameters';
  box.innerHTML = '';
  (SCHEMAS[t] || []).forEach(p => {
    const v = pre && pre[p.key] != null ? pre[p.key] : (p.default != null ? p.default : '');
    box.innerHTML += `<label class="field"><span class="fl">${esc(p.label)}</span><input id="p_${esc(p.key)}" value="${esc(v)}"></label>`;
  });
}
function openAdd(){
  EDIT = null; $('ftitle').textContent = 'Add strategy';
  ['name','instrument','account','risk','dailyloss','dd','baseline'].forEach(x => $('f_' + x).value = '');
  $('f_dailyloss').value = '0.04'; $('f_dd').value = '0.30'; $('f_baseline').value = '10000';
  $('f_enabled').checked = false;
  $('f_name').disabled = false; $('ferr').textContent = '';
  renderParams();
  $('modal').classList.add('show');
}
function openEdit(s){
  EDIT = s.name; $('ftitle').textContent = 'Edit ' + s.name;
  $('f_name').value = s.name; $('f_name').disabled = true;
  $('f_type').value = s.strategy_type;
  $('f_instrument').value = s.instrument;
  $('f_account').value = s.account_id;
  $('f_risk').value = s.risk_pct;
  $('f_enabled').checked = s.enabled;
  $('f_dailyloss').value = '0.04'; $('f_dd').value = '0.30'; $('f_baseline').value = '10000';
  $('ferr').textContent = '';
  renderParams(s.params);
  $('modal').classList.add('show');
}
const openEditIdx = i => openEdit(STRATS[i]);
const cardAct = (a, i) => act(a, STRATS[i].name);
const delIdx = i => del(STRATS[i].name);
function closeModal(){ $('modal').classList.remove('show'); }
$('modal').addEventListener('click', e => { if (e.target === $('modal')) closeModal(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });

async function save(){
  const t = $('f_type').value, params = {};
  (SCHEMAS[t] || []).forEach(p => { params[p.key] = $('p_' + p.key).value; });
  const body = {
    name: $('f_name').value, strategy_type: t,
    instrument: $('f_instrument').value,
    account_id: $('f_account').value,
    risk_pct: $('f_risk').value,
    max_daily_loss_pct: $('f_dailyloss').value,
    max_drawdown_pct: $('f_dd').value,
    baseline_equity: $('f_baseline').value,
    enabled: $('f_enabled').checked, params: params
  };
  const r = await fetch('/api/save', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
  const j = await r.json();
  if (j.ok) { closeModal(); load(); } else { $('ferr').textContent = j.error || 'Error'; }
}
async function act(a, name){ await fetch('/api/' + a + '/' + name, {method:'POST'}); load(); }
async function del(name){
  if (!confirm('Delete ' + name + '? This removes the config.')) return;
  const r = await fetch('/api/delete/' + name, {method:'POST'});
  const j = await r.json();
  if (!j.ok) alert(j.error || 'Error');
  load();
}

load();
window.POLL = setInterval(load, 10000);
</script>
</body>
</html>
"""




@app.route("/api/stats/<name>")
@login_required
def api_stats(name):
    if name not in read_configs():
        abort(404)
    st = compute_stats(name)
    cfg = read_configs()[name]
    live = read_statuses().get(name, {})
    return jsonify({"name": name, "config": {
        "instrument": cfg.get("instrument"), "account_id": cfg.get("account_id"),
        "strategy_type": cfg.get("strategy_type"), "risk_pct": cfg.get("risk_pct"),
    }, "live": {"balance": live.get("balance"), "connected": live.get("connected"),
                "open_trade": live.get("open_trade")}, "stats": st})


DETAIL_PAGE = r"""
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ApexAlgo — strategy</title>
<style>
:root{
  --bg:#121214; --card:#1A1A1D;
  --text:#EDEDEF; --val:#D2D2D7; --dim:#9A9AA2; --mut:#6C6C74;
  --hair:rgba(255,255,255,.07);
  --green:#3ECF8E; --red:#FF5C5C; --amber:#D7A63F; --gray:#8D8D95; --orange:#F08B5F;
}
*{box-sizing:border-box}
html{color-scheme:dark}
body{margin:0;padding:20px 22px 40px;background:var(--bg);color:var(--text);
  font:400 13px/1.45 'Helvetica Neue',Helvetica,Arial,sans-serif}
a{color:var(--dim);text-decoration:none}
a:hover{color:var(--text)}

.back{display:inline-block;font-size:12px;margin-bottom:12px}
.head{display:flex;align-items:center;gap:9px;margin-bottom:3px}
.dot{width:8px;height:8px;border-radius:50%;flex:none}
h1{margin:0;font:500 20px 'Helvetica Neue',Helvetica,Arial,sans-serif;letter-spacing:-.01em}
.hstatus{font-size:12px}
.meta{font:400 11.5px ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--mut);margin:0 0 18px 17px}
.demonote{margin:-8px 0 14px 17px;font-size:11px;color:var(--mut)}

.panel{background:var(--card);border-radius:10px;padding:16px 18px;margin-bottom:12px}
.panel h2{margin:0 0 10px;font:500 13px 'Helvetica Neue',Helvetica,Arial,sans-serif}
.cols2{display:grid;grid-template-columns:1fr 1.1fr;gap:12px;margin-bottom:12px}
.cols2 .panel{margin:0}

/* performance */
.perf{display:grid;grid-template-columns:1fr 1fr;column-gap:28px}
.prow{display:flex;justify-content:space-between;align-items:baseline;gap:10px;padding:8px 0;border-bottom:1px solid rgba(255,255,255,.06)}
.prow .k{font-size:11.5px;color:var(--mut)}
.prow .v{font-size:12.5px;color:var(--val);font-variant-numeric:tabular-nums;text-align:right}
.pos{color:var(--green)}
.neg{color:var(--red)}
.empty{color:var(--mut);font-size:12px;padding:20px 0}

/* equity */
.eqwrap{position:relative;height:220px;margin-top:12px}
.eqtick{position:absolute;left:0;width:42px;text-align:right;font-size:10px;color:var(--mut);font-variant-numeric:tabular-nums}
.eqsvg{position:absolute;left:52px;right:0;top:0;bottom:0}
.eqsvg svg{position:absolute;left:0;top:0;width:100%;height:100%;display:block}
.eqx{display:flex;justify-content:space-between;margin:8px 0 0 52px;font-size:10px;color:var(--mut)}

/* monthly */
.months{display:flex;gap:34px;padding:4px 6px 0;overflow-x:auto}
.mcell{display:flex;flex-direction:column;align-items:center;width:56px;flex:none}
.mval{font-size:10.5px;margin-bottom:4px;font-variant-numeric:tabular-nums}
.mup{display:flex;align-items:flex-end;width:100%}
.mdn{display:flex;align-items:flex-start;width:100%}
.mzero{height:1px;background:rgba(255,255,255,.14);width:100%}
.mbar{width:100%}
.mbar.up{background:var(--green);border-radius:3px 3px 0 0}
.mbar.dn{background:var(--red);border-radius:0 0 3px 3px}
.mlab{font-size:10.5px;color:var(--mut);margin-top:7px;white-space:nowrap}

/* trades */
.tblwrap{overflow-x:auto}
.tbl{min-width:600px}
.trow{display:grid;grid-template-columns:1.1fr .7fr 1fr 1fr .6fr 1fr .7fr;gap:8px;padding:8px 0;border-bottom:1px solid rgba(255,255,255,.05)}
.trow.thead{border-bottom:1px solid rgba(255,255,255,.1);padding:8px 0 7px}
.trow.thead span{font-size:10px;letter-spacing:.1em;text-transform:uppercase;color:var(--mut)}
.trow span{font-size:12px;color:var(--val);font-variant-numeric:tabular-nums}
.trow .rt{text-align:right}
.trow .dir{font-size:11.5px;color:var(--dim)}
.trow .res{font-size:11px;text-align:right}

@media (max-width:900px){ .cols2{grid-template-columns:1fr} }
@media (max-width:640px){ body{padding:14px 14px 32px} .perf{grid-template-columns:1fr} }
</style>
</head>
<body>

<a class="back" href="/">← back</a>
<div class="head">
  <span class="dot" id="sdot" hidden></span>
  <h1 id="sname">…</h1>
  <span class="hstatus" id="sstatus"></span>
</div>
<div class="meta" id="smeta"></div>

<div class="cols2">
  <div class="panel">
    <h2>Performance</h2>
    <div class="perf" id="perf"></div>
  </div>
  <div class="panel">
    <h2>Equity curve</h2>
    <div class="eqwrap" id="eqchart"></div>
    <div class="eqx" id="eqx"></div>
  </div>
</div>

<div class="panel">
  <h2>Monthly</h2>
  <div class="months" id="months"></div>
</div>

<div class="panel">
  <h2>Recent trades</h2>
  <div class="tblwrap"><div class="tbl" id="trades"></div></div>
</div>

<script>
/* ================= helpers ================= */
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmtPnl = v => { v = v || 0; return v === 0 ? '£0.00' : (v > 0 ? '+£' : '−£') + Math.abs(v).toLocaleString('en-GB', {minimumFractionDigits:2, maximumFractionDigits:2}); };
const pnlCls = v => (v || 0) < 0 ? 'neg' : 'pos';
const num2 = v => (+v).toLocaleString('en-GB', {minimumFractionDigits:2, maximumFractionDigits:2});
const STATUS = { running:'var(--green)', paused:'var(--amber)', stopped:'var(--gray)', killed:'var(--red)', disconnected:'var(--orange)', stale:'var(--red)' };
function statusOf(s){
  if (s.enabled == null) return null;
  if (!s.enabled) return 'stopped';
  if (s.killed) return 'killed';
  if (s.paused) return 'paused';
  if (s.connected === false) return 'disconnected';
  if (s.stale_seconds != null && s.stale_seconds > 120) return 'stale';
  return 'running';
}

/* ================= load ================= */
const NAME = decodeURIComponent((location.pathname.match(/\/strategy\/([^\/]+)/) || [])[1] || '')
          || new URLSearchParams(location.search).get('name') || '';

async function loadDetail(){
  let d;
  {
    try {
      const r = await fetch('/api/strategy/' + encodeURIComponent(NAME));
      if (r.status === 401) { location = '/login'; return; }
      if (!r.ok) throw new Error(r.status);
      d = await r.json();
    } catch (e) {
      $('perf').innerHTML=''; return;
    }
  }
  render(d);
}

/* ================= render ================= */
function render(d){
  document.title = 'ApexAlgo — ' + (d.name || NAME);
  $('sname').textContent = d.name || NAME || '—';
  const st = statusOf(d);
  if (st) {
    $('sdot').hidden = false;
    $('sdot').style.background = STATUS[st];
    $('sstatus').textContent = st;
    $('sstatus').style.color = STATUS[st];
  }
  $('smeta').textContent = [
    d.instrument,
    d.account_id,
    d.strategy_type,
    d.risk_pct != null ? 'risk ' + (d.risk_pct * 100).toFixed(2) + '%' : null
  ].filter(Boolean).join(' · ');

  renderPerf(d.stats || {});
  drawEquity(d.equity);
  drawMonthly(d.monthly);
  drawTrades(d.trades);
}

function renderPerf(s){
  const money = v => v == null ? null : fmtPnl(v);
  const cls   = v => v == null ? '' : pnlCls(v);
  const pct1  = v => v == null ? null : v.toFixed(1) + '%';
  const streak = s.streak_n != null ? s.streak_n + ' ' + (s.streak_type || '') : null;
  const frac = (w, t) => (w == null || t == null) ? null : `${w}/${t} (${t ? Math.round(w / t * 100) : 0}%)`;
  const rows = [   // [label, value, class] — same 14 stats, same order as the old page
    ['Trades',         s.trades,                            ''],
    ['Win rate',       s.win_rate_pct != null ? Math.round(s.win_rate_pct) + '%' : null, ''],
    ['Total P&L',      money(s.total_pnl),                  cls(s.total_pnl)],
    ['Gain',           s.gain_pct != null ? (s.gain_pct > 0 ? '+' : '') + s.gain_pct.toFixed(2) + '%' : null, cls(s.gain_pct)],
    ['Profit factor',  s.profit_factor != null ? (+s.profit_factor).toFixed(2) : null, ''],
    ['Expectancy',     money(s.expectancy),                 cls(s.expectancy)],
    ['Avg win',        money(s.avg_win),                    cls(s.avg_win)],
    ['Avg loss',       money(s.avg_loss),                   cls(s.avg_loss)],
    ['Best',           money(s.best),                       cls(s.best)],
    ['Worst',          money(s.worst),                      cls(s.worst)],
    ['Max drawdown',   pct1(s.max_drawdown_pct),            ''],
    ['Current streak', streak,                              s.streak_type === 'L' ? 'neg' : s.streak_type === 'W' ? 'pos' : ''],
    ['Longs won',      frac(s.longs_won, s.longs_total),    ''],
    ['Shorts won',     frac(s.shorts_won, s.shorts_total),  '']
  ];
  $('perf').innerHTML = rows.map(([k, v, c]) =>
    `<div class="prow"><span class="k">${k}</span><span class="v ${c}">${v == null ? '—' : esc(v)}</span></div>`
  ).join('');
}

function drawEquity(eqRaw){
  const wrap = $('eqchart'), xl = $('eqx');
  if (!eqRaw || eqRaw.length < 2) { wrap.innerHTML = '<div class="empty">No equity data yet.</div>'; xl.innerHTML = ''; return; }
  const pts = eqRaw.map(p => typeof p === 'number' ? {v: p} : p);
  const vs = pts.map(p => p.v), mn = Math.min(...vs), mx = Math.max(...vs), span = (mx - mn) || 1;
  const W = 600, H = 220, PT = 12, PB = 14;
  const y = v => H - PB - (v - mn) / span * (H - PT - PB);
  const x = i => i / (pts.length - 1) * W;
  const line = pts.map((p, i) => x(i).toFixed(1) + ',' + y(p.v).toFixed(1)).join(' ');
  // nice y ticks
  const pow = Math.pow(10, Math.floor(Math.log10(span / 4)));
  const step = [1, 2, 5, 10].map(m => m * pow).find(s => span / s <= 5) || 5 * pow;
  const ticks = []; for (let t = Math.ceil(mn / step) * step; t <= mx + 1e-9; t += step) ticks.push(t);
  const up = vs[vs.length - 1] >= vs[0];
  const col = up ? 'var(--green)' : 'var(--red)';
  const fill = up ? 'rgba(62,207,142,.08)' : 'rgba(255,92,92,.08)';
  wrap.innerHTML =
    ticks.map(t => `<div class="eqtick" style="top:${(y(t) - 7).toFixed(0)}px">${t.toLocaleString('en-GB')}</div>`).join('') +
    `<div class="eqsvg"><svg viewBox="0 0 600 220" preserveAspectRatio="none">
       <path d="${ticks.map(t => 'M0 ' + y(t).toFixed(1) + ' H600').join(' ')}" stroke="rgba(255,255,255,.06)" stroke-width="1" fill="none"></path>
       <polygon points="0,${H} ${line} ${W},${H}" fill="${fill}"></polygon>
       <polyline points="${line}" fill="none" stroke="${col}" stroke-width="1.6" vector-effect="non-scaling-stroke"></polyline>
     </svg></div>`;
  xl.innerHTML = (pts[0].t && pts[pts.length - 1].t)
    ? `<span>${esc(pts[0].t)}</span><span>${esc(pts[pts.length - 1].t)}</span>` : '';
}

function drawMonthly(ms){
  const box = $('months');
  if (!ms || !ms.length) { box.innerHTML = '<div class="empty">No closed months yet.</div>'; return; }
  const maxUp = Math.max(0, ...ms.map(m => m.pct));
  const maxDn = Math.max(0, ...ms.map(m => -m.pct));
  const T = 130;
  const uh = (maxUp + maxDn) ? T * maxUp / (maxUp + maxDn) : 0;
  const dh = T - uh;
  box.innerHTML = ms.map(m => {
    const neg = m.pct < 0, mag = Math.abs(m.pct);
    const h = (neg ? (maxDn ? mag / maxDn * dh : 0) : (maxUp ? mag / maxUp * uh : 0)).toFixed(1);
    const lbl = (m.pct > 0 ? '+' : '') + (+m.pct.toFixed(2)) + '%';
    return `<div class="mcell">
      <div class="mval ${neg ? 'neg' : 'pos'}">${lbl}</div>
      <div class="mup" style="height:${uh.toFixed(1)}px">${neg ? '' : `<div class="mbar up" style="height:${h}px"></div>`}</div>
      <div class="mzero"></div>
      <div class="mdn" style="height:${dh.toFixed(1)}px">${neg ? `<div class="mbar dn" style="height:${h}px"></div>` : ''}</div>
      <div class="mlab">${esc(m.month)}</div>
    </div>`;
  }).join('');
}

function drawTrades(ts){
  const head = `<div class="trow thead">
    <span>Date</span><span>Dir</span><span class="rt">Entry</span><span class="rt">Exit</span>
    <span class="rt">Units</span><span class="rt">P&amp;L</span><span class="rt">Result</span></div>`;
  if (!ts || !ts.length) { $('trades').innerHTML = head + '<div class="empty">No trades yet.</div>'; return; }
  $('trades').innerHTML = head + ts.map(t => `<div class="trow">
    <span>${esc(t.date)}</span>
    <span class="dir">${esc(t.dir)}</span>
    <span class="rt">${num2(t.entry)}</span>
    <span class="rt">${num2(t.exit)}</span>
    <span class="rt">${esc(t.units)}</span>
    <span class="rt ${pnlCls(t.pnl)}">${fmtPnl(t.pnl)}</span>
    <span class="res ${pnlCls(t.pnl)}">${esc(t.result || (t.pnl < 0 ? 'LOSS' : 'WIN'))}</span>
  </div>`).join('');
}

loadDetail();
</script>
</body>
</html>
"""




@app.route("/api/strategy/<name>")
@login_required
def api_strategy(name):
    if name not in read_configs():
        abort(404)
    cfg = read_configs()[name]
    live = read_statuses().get(name, {})
    st = compute_stats(name)
    out = {
        "name": name,
        "instrument": cfg.get("instrument"),
        "account_id": cfg.get("account_id"),
        "strategy_type": cfg.get("strategy_type"),
        "risk_pct": cfg.get("risk_pct"),
        "enabled": cfg.get("enabled", False),
        "paused": os.path.exists(pause_file(name)),
        "killed": live.get("killed"),
        "connected": live.get("connected"),
        "stale_seconds": live.get("stale_seconds"),
        "stats": None, "equity": [], "monthly": [], "trades": [],
    }
    if st and st.get("trades"):
        out["stats"] = {
            "trades": st["trades"],
            "win_rate_pct": st["win_rate"],
            "total_pnl": st["total_pnl"],
            "gain_pct": st["gain_pct"],
            "profit_factor": st["profit_factor"],
            "expectancy": st["expectancy"],
            "avg_win": st["avg_win"],
            "avg_loss": st["avg_loss"],
            "best": st["best"],
            "worst": st["worst"],
            "max_drawdown_pct": st["max_drawdown"],
            "streak_n": abs(st["streak"]),
            "streak_type": "W" if st["streak"] >= 0 else "L",
            "longs_won": st["longs_won"], "longs_total": st["longs"],
            "shorts_won": st["shorts_won"], "shorts_total": st["shorts"],
        }
        out["equity"] = st["equity"]
        out["monthly"] = st["monthly"]
        out["trades"] = [
            {"date": t["date"], "dir": t["direction"], "entry": t["entry"],
             "exit": t["exit"], "units": t["units"], "pnl": t["pnl"],
             "result": t["result"]}
            for t in st["recent"]
        ]
    return jsonify(out)


@app.route("/strategy/<name>")
@login_required
def strategy_detail(name):
    if name not in read_configs():
        abort(404)
    return render_template_string(DETAIL_PAGE, name=name)





WALL_PAGE = r"""
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ApexAlgo — Monitor</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
:root{
  --bg-a:#1b2530; --bg-b:#060708;
  --panel:#16181c;
  --hair:rgba(255,255,255,.07);
  --text:#EDEEF0; --val:#CDD1D6; --dim:#8B8F96; --mut:#5B5F66;
  --green:#3ECF8E; --red:#FF5C5C; --amber:#E0A63E; --grey:#8D8D95;
  --hud:#5EC8FF; /* ambient background HUD accent only — never used for data/status */
  --tile-width:400px; --gap:32px;
  --icon-gutter:150px; /* clear strip reserved for desktop icons (left edge); set 0 to disable, or move to the right/bottom by editing .grid padding below */
}
*{box-sizing:border-box}
html,body{
  margin:0;height:100%;overflow:auto;
  background:
    radial-gradient(34% 34% at 50% 50%, rgba(94,200,255,.06) 0%, rgba(94,200,255,0) 100%),
    radial-gradient(62% 62% at 50% 50%, var(--bg-a) 0%, var(--bg-b) 76%);
  background-attachment:fixed;
  font-family:'Helvetica Neue',Helvetica,Arial,sans-serif;
  -webkit-font-smoothing:antialiased;
  user-select:none;
}
html::-webkit-scrollbar,body::-webkit-scrollbar{display:none}

/* ---- ambient background chrome: subtle sci-fi HUD dressing, decorative only ---- */
.hud{position:fixed;inset:0;z-index:0;pointer-events:none;overflow:hidden}
.hud-grid{
  position:absolute;inset:-10%;
  background-image:
    linear-gradient(rgba(94,200,255,.06) 1px, transparent 1px),
    linear-gradient(90deg, rgba(94,200,255,.06) 1px, transparent 1px);
  background-size:54px 54px;
  -webkit-mask-image:radial-gradient(60% 60% at 50% 50%, #000 30%, transparent 80%);
  mask-image:radial-gradient(60% 60% at 50% 50%, #000 30%, transparent 80%);
}
.hud-rings{
  position:absolute;top:50%;left:50%;width:min(82vw,82vh);height:min(82vw,82vh);
  transform:translate(-50%,-50%);
}
.hud-rings circle{fill:none;stroke:var(--hud)}
.hud-rings .r1{opacity:.07}
.hud-rings .r2{opacity:.10}
.hud-rings .ticks{opacity:.12}
.hud-rings .arc{opacity:.34;animation:hudspin 160s linear infinite;transform-origin:400px 400px}
@keyframes hudspin{to{transform:rotate(360deg)}}
.hud-corner{position:fixed;width:44px;height:44px;opacity:.2;border:0 solid var(--hud)}
.hud-corner.tl{top:20px;left:20px;border-width:1.5px 0 0 1.5px}
.hud-corner.tr{top:20px;right:20px;border-width:1.5px 1.5px 0 0}
.hud-corner.bl{bottom:20px;left:20px;border-width:0 0 1.5px 1.5px}
.hud-corner.br{bottom:20px;right:20px;border-width:0 1.5px 1.5px 0}

.grid{
  position:relative;z-index:1;
  min-height:100vh;min-height:100dvh;
  box-sizing:border-box;
  display:flex;
  flex-flow:row wrap;
  align-items:flex-start;         /* panels size to their own content — never stretch to row height */
  align-content:safe center;      /* centers the cluster; falls back to top if content ever overflows, so it stays scrollable */
  justify-content:safe center;
  gap:var(--gap);
  padding:15vh 6vw 14vh calc(6vw + var(--icon-gutter));
}

.panel{
  width:var(--tile-width);
  flex:0 0 var(--tile-width);
  background:
    linear-gradient(180deg, rgba(255,255,255,.04), rgba(255,255,255,0) 44%),
    rgba(22,24,28,.74);
  backdrop-filter:blur(22px) saturate(1.15);
  -webkit-backdrop-filter:blur(22px) saturate(1.15);
  border:1px solid rgba(255,255,255,.08);
  border-radius:18px;
  padding:22px 24px 20px;
  display:flex;flex-direction:column;min-width:0;
  box-shadow:0 24px 48px -16px rgba(0,0,0,.55), 0 2px 0 rgba(255,255,255,.02) inset;
  transition:filter .4s ease;
  animation:panelIn .5s ease;
}
@keyframes panelIn{from{opacity:0}to{opacity:1}}
.panel[data-state="stopped"],
.panel[data-state="killed"],
.panel[data-state="disconnected"]{filter:saturate(.75);opacity:.74}

.phead{display:flex;align-items:baseline;gap:10px;min-width:0}
.pname{
  font-size:15px;font-weight:600;color:var(--text);
  letter-spacing:-.01em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0;
}
.pbadge{margin-left:auto;display:flex;align-items:center;gap:6px;font-size:11.5px;white-space:nowrap;flex:none}
.pdot{width:7px;height:7px;border-radius:50%;flex:none}
.pmeta{
  font-size:11.5px;color:var(--mut);margin:5px 0 0;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
}
.headline{
  font-size:34px;font-weight:300;letter-spacing:-.02em;line-height:1;
  margin-top:18px;font-variant-numeric:tabular-nums;transition:color .4s;
}
.hlabel{font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:var(--mut);margin:6px 0 14px}

.stats{display:grid;grid-template-columns:1fr 1fr;gap:9px 18px;padding:13px 0;border-top:1px solid var(--hair);border-bottom:1px solid var(--hair)}
.srow{display:flex;justify-content:space-between;align-items:baseline;gap:8px;min-width:0}
.srow .k{font-size:11px;color:var(--mut);white-space:nowrap}
.srow .v{font-size:12.5px;color:var(--val);font-variant-numeric:tabular-nums;white-space:nowrap;transition:color .4s}

.chartwrap{height:86px;flex:none;position:relative;margin-top:16px}
.chartwrap canvas{position:absolute;inset:0;width:100% !important;height:100% !important}

.pos{color:var(--green)}
.neg{color:var(--red)}

/* ---- centered top clock ---- */
.clock{
  position:fixed;top:3.5vh;left:50%;transform:translateX(-50%);
  z-index:2;text-align:center;pointer-events:none;
}
.clock-time{
  font-size:46px;font-weight:200;letter-spacing:.02em;color:var(--text);
  font-variant-numeric:tabular-nums;line-height:1;
}
.clock-date{
  font-size:12.5px;letter-spacing:.16em;text-transform:uppercase;
  color:var(--dim);margin-top:9px;
}

/* ---- bottom price ticker ---- */
.ticker{
  position:fixed;left:0;right:0;bottom:var(--ticker-bottom,52px);
  z-index:2;pointer-events:none;
  display:flex;flex-flow:row nowrap;justify-content:center;align-items:center;
  gap:26px;padding:0 4vw;overflow:hidden;white-space:nowrap;
}
.tick{display:flex;align-items:baseline;gap:8px;flex:none}
.tick .sym{font-size:12px;font-weight:600;color:var(--val);letter-spacing:.02em}
.tick .px{font-size:12px;color:var(--dim);font-variant-numeric:tabular-nums}
.tick .chg{font-size:11.5px;font-variant-numeric:tabular-nums}
</style>
</head>
<body>

<div class="hud" aria-hidden="true">
  <div class="hud-grid"></div>
  <svg class="hud-rings" viewBox="0 0 800 800">
    <circle class="r1" cx="400" cy="400" r="368" stroke-width="1"></circle>
    <circle class="r2" cx="400" cy="400" r="300" stroke-width="1"></circle>
    <circle class="ticks" cx="400" cy="400" r="300" stroke-width="9" stroke-dasharray="1.5 13"></circle>
    <circle class="arc" cx="400" cy="400" r="368" stroke-width="2" stroke-linecap="round" stroke-dasharray="160 2200"></circle>
  </svg>
  <span class="hud-corner tl"></span><span class="hud-corner tr"></span>
  <span class="hud-corner bl"></span><span class="hud-corner br"></span>
</div>
<div class="clock" id="clock">
  <div class="clock-time" id="clkTime">--:--:--</div>
  <div class="clock-date" id="clkDate"></div>
</div>
<main class="grid" id="grid"></main>
<div class="ticker" id="ticker"></div>

<script>
/* ============ config / theme ============ */
const KEY = "{{key}}";  // injected by Flask
const REFRESH_MS = 15000;
const cssVar = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const GREEN = cssVar('--green'), RED = cssVar('--red'), AMBER = cssVar('--amber'), GREY = cssVar('--grey');
const STATUS_COLOR = { running: GREEN, paused: AMBER, stopped: GREY, killed: RED, disconnected: RED };

function statusOf(s){
  if (!s.enabled) return 'stopped';
  if (s.killed) return 'killed';
  if (s.paused) return 'paused';
  if (s.connected === false) return 'disconnected';
  return 'running';
}

/* ============ formatting ============ */
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmtPnl = v => { v = v || 0; return v === 0 ? '+£0.00' : (v > 0 ? '+£' : '−£') + Math.abs(v).toLocaleString('en-GB', {minimumFractionDigits:2, maximumFractionDigits:2}); };
const fmtBal = v => v == null ? '–' : '£' + (+v).toLocaleString('en-GB', {maximumFractionDigits:0});
const cls = v => (v || 0) < 0 ? 'neg' : 'pos';
const pct1 = v => v == null ? '–' : (+v).toFixed(1) + '%';

/* ============ equity mini-chart (Chart.js) ============ */
const charts = new Map();
function hexToRgba(hex, a){
  const h = hex.replace('#','');
  const n = parseInt(h.length === 3 ? h.split('').map(c => c + c).join('') : h, 16);
  return `rgba(${(n>>16)&255},${(n>>8)&255},${n&255},${a})`;
}
function dynamicGradient(ctx){
  const { chartArea } = ctx.chart;
  if (!chartArea) return;
  const color = ctx.chart.data.datasets[0].borderColor;
  const g = ctx.chart.ctx.createLinearGradient(0, chartArea.top, 0, chartArea.bottom);
  g.addColorStop(0, hexToRgba(color, .24));
  g.addColorStop(1, hexToRgba(color, 0));
  return g;
}
function makeChart(canvas, data, color){
  return new Chart(canvas.getContext('2d'), {
    type: 'line',
    data: { labels: data.map((_, i) => i), datasets: [{
      data, borderColor: color, borderWidth: 1.6, pointRadius: 0, tension: .25,
      fill: true, backgroundColor: dynamicGradient
    }]},
    options: {
      responsive: true, maintainAspectRatio: false, animation: false, events: [],
      layout: { padding: 0 },
      scales: { x: { display: false }, y: { display: false } },
      plugins: { legend: { display: false }, tooltip: { enabled: false } }
    }
  });
}

/* ============ panel DOM ============ */
function skeleton(name){
  return `<div class="panel" data-name="${esc(name)}">
    <div class="phead">
      <span class="pname" data-f="name"></span>
      <span class="pbadge" data-f="badge"><span class="pdot" data-f="dot"></span><span data-f="statustext"></span></span>
    </div>
    <div class="pmeta" data-f="meta"></div>
    <div class="headline" data-f="daily"></div>
    <div class="hlabel">daily P&amp;L</div>
    <div class="stats">
      <div class="srow"><span class="k">balance</span><span class="v" data-f="balance"></span></div>
      <div class="srow"><span class="k">unrealized</span><span class="v" data-f="unrealized"></span></div>
      <div class="srow"><span class="k">total p&amp;l</span><span class="v" data-f="total"></span></div>
      <div class="srow"><span class="k">win rate</span><span class="v" data-f="winrate"></span></div>
      <div class="srow"><span class="k">profit factor</span><span class="v" data-f="pf"></span></div>
      <div class="srow"><span class="k">max dd</span><span class="v" data-f="dd"></span></div>
      <div class="srow"><span class="k">trades</span><span class="v" data-f="trades"></span></div>
      <div class="srow"></div>
    </div>
    <div class="chartwrap"><canvas></canvas></div>
  </div>`;
}
function setStat(el, key, val, extraCls){
  const n = el.querySelector('[data-f=' + key + ']');
  n.textContent = val;
  n.className = 'v' + (extraCls ? ' ' + extraCls : '');
}
function paint(el, s){
  const st = statusOf(s), color = STATUS_COLOR[st];
  el.dataset.state = st;
  el.querySelector('[data-f=name]').textContent = s.name;
  el.querySelector('[data-f=badge]').style.color = color;
  el.querySelector('[data-f=dot]').style.background = color;
  el.querySelector('[data-f=statustext]').textContent = st;

  const ot = s.open_trade;
  const posTxt = ot ? `${ot.direction} ${ot.units}u @ ${(+ot.entry).toFixed(2)}` : 'flat';
  const posCls = ot ? (ot.direction === 'SHORT' ? 'neg' : 'pos') : '';
  el.querySelector('[data-f=meta]').innerHTML =
    `${esc(s.instrument)} · risk ${(s.risk_pct * 100).toFixed(2)}% · <span class="${posCls}">${esc(posTxt)}</span>`;

  const daily = s.daily_pnl || 0;
  const dEl = el.querySelector('[data-f=daily]');
  dEl.textContent = fmtPnl(daily);
  dEl.className = 'headline ' + cls(daily);

  setStat(el, 'balance', fmtBal(s.balance));
  setStat(el, 'unrealized', fmtPnl(s.unrealized_pnl), cls(s.unrealized_pnl));
  setStat(el, 'total', fmtPnl(s.total_pnl), cls(s.total_pnl));
  setStat(el, 'winrate', s.win_rate == null ? '–' : Math.round(s.win_rate) + '%');
  setStat(el, 'pf', s.profit_factor == null ? '–' : (+s.profit_factor).toFixed(2));
  setStat(el, 'dd', pct1(s.max_drawdown));
  setStat(el, 'trades', s.trades ?? '–');

  const eq = (s.equity || []).map(p => typeof p === 'number' ? p : p.v).filter(v => v != null);
  const lineColor = daily < 0 ? RED : GREEN;
  let ch = charts.get(s.name);
  if (eq.length > 1){
    if (!ch){
      ch = makeChart(el.querySelector('canvas'), eq, lineColor);
      charts.set(s.name, ch);
    } else {
      ch.data.labels = eq.map((_, i) => i);
      ch.data.datasets[0].data = eq;
      ch.data.datasets[0].borderColor = lineColor;
      ch.update('none');
    }
  } else if (ch){
    // No equity data (e.g. the trade log was reset). Without this the chart
    // keeps its last drawing forever, showing a curve for a strategy with
    // zero trades.
    ch.data.labels = [];
    ch.data.datasets[0].data = [];
    ch.update('none');
  }
}

/* ============ render loop ============ */
function renderAll(list){
  const grid = document.getElementById('grid');
  const seen = new Set();
  list.forEach(s => {
    seen.add(s.name);
    let el = grid.querySelector('.panel[data-name="' + CSS.escape(s.name) + '"]');
    if (!el){
      grid.insertAdjacentHTML('beforeend', skeleton(s.name));
      el = grid.lastElementChild;
    }
    paint(el, s);
  });
  [...grid.querySelectorAll('.panel')].forEach(el => {
    if (!seen.has(el.dataset.name)){
      const c = charts.get(el.dataset.name); if (c) c.destroy();
      charts.delete(el.dataset.name);
      el.remove();
    }
  });
}

let loading = false;
async function load(){
  if (loading) return; loading = true;
  let data;
  try {
    const r = await fetch('/api/wall?key=' + encodeURIComponent(KEY));
    if (!r.ok) throw new Error(String(r.status));
    data = await r.json();
  } catch (e) {
    loading = false; return;
  } finally { loading = false; }
  renderAll(data.strategies || []);
}

/* ============ clock ============ */
function tick(){
  const d = new Date();
  document.getElementById('clkTime').textContent =
    d.toLocaleTimeString('en-GB', {hour:'2-digit', minute:'2-digit', second:'2-digit'});
  document.getElementById('clkDate').textContent =
    d.toLocaleDateString('en-GB', {weekday:'long', day:'numeric', month:'long', year:'numeric'});
}

/* ============ price ticker ============ */
const TICKER_MS = 60000;
const fmtChg = v => v == null ? '' : (v >= 0 ? '+' : '−') + Math.abs(v).toFixed(2) + '%';
async function loadTicker(){
  let data;
  try {
    const r = await fetch('/api/ticker?key=' + encodeURIComponent(KEY));
    if (!r.ok) throw new Error(String(r.status));
    data = await r.json();
  } catch (e) { return; }
  const q = data.quotes || [];
  const bar = document.getElementById('ticker');
  if (!q.length){ bar.innerHTML = ''; return; }
  bar.innerHTML = q.map(t => {
    const c = t.change_pct == null ? '' : (t.change_pct < 0 ? 'neg' : 'pos');
    const px = t.price == null ? '–' : (+t.price).toLocaleString('en-GB', {minimumFractionDigits:2, maximumFractionDigits:2});
    return `<span class="tick"><span class="sym">${esc(t.symbol)}</span>`
         + `<span class="px">${px}</span>`
         + `<span class="chg ${c}">${fmtChg(t.change_pct)}</span></span>`;
  }).join('');
}

tick();
setInterval(tick, 1000);
loadTicker();
setInterval(loadTicker, TICKER_MS);
load();
setInterval(load, REFRESH_MS);
</script>
</body>
</html>
"""


def _wall_authed():
    return request.args.get("key") == WALL_KEY


@app.route("/api/wall")
def api_wall():
    if not _wall_authed():
        abort(403)
    configs = read_configs()
    statuses = read_statuses()
    out = []
    for name, cfg in sorted(configs.items()):
        live = statuses.get(name, {})
        st = compute_stats(name)
        panel = {
            "name": name,
            "instrument": cfg.get("instrument"),
            "risk_pct": cfg.get("risk_pct"),
            "enabled": cfg.get("enabled", False),
            "connected": live.get("connected"),
            "paused": os.path.exists(pause_file(name)),
            "killed": live.get("killed"),
            "stale_seconds": live.get("stale_seconds"),
            "balance": live.get("balance"),
            "daily_pnl": live.get("daily_pnl"),
            "unrealized_pnl": live.get("unrealized_pnl", 0),
            "open_trade": live.get("open_trade"),
            "trades": 0, "win_rate": None, "profit_factor": None,
            "total_pnl": 0, "max_drawdown": 0, "equity": [],
        }
        if st and st.get("trades"):
            panel.update({
                "trades": st["trades"], "win_rate": st["win_rate"],
                "profit_factor": st["profit_factor"], "total_pnl": st["total_pnl"],
                "max_drawdown": st["max_drawdown"], "equity": st["equity"],
            })
        out.append(panel)
    return jsonify({"strategies": out})


@app.route("/api/ticker")
def api_ticker():
    if not _wall_authed():
        abort(403)
    return jsonify({"quotes": get_ticker_quotes()})


@app.route("/wall")
def wall():
    if not _wall_authed():
        return "Forbidden. Append ?key=YOUR_WALL_KEY to the URL.", 403
    return render_template_string(WALL_PAGE, key=WALL_KEY)


@app.route("/")
@login_required
def index():
    return render_template_string(PAGE)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT)
