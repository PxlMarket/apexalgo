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
import secrets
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

    # equity curve from baseline
    base = 10000.0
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
LOGIN_PAGE = """
<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>ApexAlgo login</title>
<style>body{font-family:system-ui;background:#0d1117;color:#e6edf3;display:flex;
height:100vh;margin:0;align-items:center;justify-content:center}
form{background:#161b22;padding:28px;border:1px solid #30363d;border-radius:10px;width:260px}
h1{font-size:16px;margin:0 0 16px}input{width:100%;padding:9px;margin:6px 0;box-sizing:border-box;
background:#0d1117;border:1px solid #30363d;border-radius:6px;color:#e6edf3}
button{width:100%;padding:9px;background:#238636;border:0;border-radius:6px;color:#fff;
font-weight:600;cursor:pointer;margin-top:8px}.err{color:#f85149;font-size:13px}</style>
<form method=post><h1>ApexAlgo</h1>
{% if error %}<div class=err>{{error}}</div>{% endif %}
<input type=password name=password placeholder=Password autofocus>
<button>Log in</button></form>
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
        merged.append({
            "name": name, "instrument": cfg.get("instrument"),
            "account_id": cfg.get("account_id"),
            "strategy_type": cfg.get("strategy_type"),
            "risk_pct": cfg.get("risk_pct"), "enabled": cfg.get("enabled", False),
            "params": cfg.get("params", {}),
            "connected": s.get("connected"), "balance": s.get("balance"),
            "daily_pnl": s.get("daily_pnl"), "cumulative_pnl": s.get("cumulative_pnl"),
            "max_drawdown_pct": s.get("max_drawdown_pct"),
            "open_trade": s.get("open_trade"), "killed": s.get("killed"),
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
    p = config_path(name)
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
    p = config_path(name)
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

    editing = os.path.exists(config_path(name))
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

    json.dump(cfg, open(config_path(name), "w"), indent=2)
    return jsonify({"ok": True})


# ---------- main page ----------
PAGE = """
<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>ApexAlgo</title>
<style>
body{font-family:system-ui,sans-serif;background:#0d1117;color:#e6edf3;margin:0;padding:16px}
.top{display:flex;justify-content:space-between;align-items:center;margin-bottom:14px}
h1{font-size:18px;margin:0}
button{cursor:pointer;border:0;border-radius:6px;padding:7px 12px;font-weight:600;font-size:13px}
.add{background:#238636;color:#fff}.logout{background:#30363d;color:#e6edf3}
.grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(300px,1fr))}
.card{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:14px}
.name{font-weight:600;font-size:15px}
.row{display:flex;justify-content:space-between;margin:4px 0;font-size:13px}
.k{color:#8b949e}.pos{color:#3fb950}.neg{color:#f85149}.muted{color:#8b949e}
.badge{font-size:11px;padding:2px 7px;border-radius:10px}
.on{background:#238636}.off{background:#6e7681}.dead{background:#da3633}.pause{background:#9e6a03}
.actions{display:flex;gap:6px;margin-top:10px;flex-wrap:wrap}
.actions button{font-size:12px;padding:5px 9px;background:#21262d;color:#e6edf3;border:1px solid #30363d}
.actions .danger{border-color:#da3633;color:#f85149}
.updated{font-size:11px;color:#8b949e;margin-top:8px}
.modal{position:fixed;inset:0;background:rgba(0,0,0,.6);display:none;align-items:center;justify-content:center}
.modal.show{display:flex}
.form{background:#161b22;border:1px solid #30363d;border-radius:10px;padding:20px;width:340px;max-height:90vh;overflow:auto}
.form h2{font-size:15px;margin:0 0 12px}
.form label{display:block;font-size:12px;color:#8b949e;margin-top:8px}
.form input,.form select{width:100%;box-sizing:border-box;padding:8px;margin-top:3px;
background:#0d1117;border:1px solid #30363d;border-radius:6px;color:#e6edf3}
.form .save{background:#238636;color:#fff;width:100%;margin-top:14px;padding:9px}
.ferr{color:#f85149;font-size:12px;margin-top:8px}
</style></head><body>
<div class=top><h1>ApexAlgo strategies</h1>
<div><button class=add onclick=openAdd()>+ Add strategy</button>
<button class=logout onclick="location='/logout'">Log out</button></div></div>
<div class=grid id=grid></div>

<div class=modal id=modal><div class=form>
<h2 id=ftitle>Add strategy</h2>
<label>Name (lowercase, hyphens)<input id=f_name></label>
<label>Strategy type<select id=f_type onchange=renderParams()></select></label>
<label>Instrument<input id=f_instrument placeholder=NAS100_USD></label>
<label>Account ID<input id=f_account placeholder=101-004-XXXXXXXX-002></label>
<label>Risk % (0.0075 = 0.75%)<input id=f_risk placeholder=0.0075></label>
<label>Max daily loss %<input id=f_dailyloss placeholder=0.04></label>
<label>Max drawdown % (kill)<input id=f_dd placeholder=0.30></label>
<label>Baseline equity<input id=f_baseline placeholder=10000></label>
<div id=paramfields></div>
<label><input type=checkbox id=f_enabled style=width:auto> Enabled</label>
<div class=ferr id=ferr></div>
<button class=save onclick=save()>Save</button>
<button class=logout style=width:100%;margin-top:6px onclick=closeModal()>Cancel</button>
</div></div>

<script>
let SCHEMAS={}, EDIT=null;
async function load(){
 const r=await fetch('/api/status'); if(r.status==401){location='/login';return}
 const d=await r.json(); SCHEMAS=d.schemas;
 const sel=document.getElementById('f_type'); sel.innerHTML='';
 for(const t in SCHEMAS){const o=document.createElement('option');o.value=t;o.textContent=t;sel.appendChild(o)}
 const g=document.getElementById('grid'); g.innerHTML='';
 if(!d.strategies.length){g.innerHTML='<div class=muted>No strategies. Add one.</div>';return}
 for(const s of d.strategies){
  const pnl=s.daily_pnl||0, cum=s.cumulative_pnl||0;
  let st;
  if(!s.enabled) st='<span class="badge off">stopped</span>';
  else if(s.killed) st='<span class="badge dead">killed</span>';
  else if(s.paused) st='<span class="badge pause">paused</span>';
  else if(s.connected===false) st='<span class="badge dead">disconnected</span>';
  else if(s.stale_seconds!=null&&s.stale_seconds>120) st='<span class="badge dead">stale</span>';
  else st='<span class="badge on">running</span>';
  const ot=s.open_trade?`${s.open_trade.direction} ${s.open_trade.units}u @ ${(+s.open_trade.entry).toFixed(2)}`:'flat';
  const bal=s.balance!=null?'£'+(+s.balance).toLocaleString(undefined,{maximumFractionDigits:2}):'-';
  g.innerHTML+=`<div class=card>
   <div class=row><a class=name href="/strategy/${s.name}" style="color:#58a6ff;text-decoration:none">${s.name}</a>${st}</div>
   <div class=row><span class=k>instrument</span><span>${s.instrument}</span></div>
   <div class=row><span class=k>account</span><span class=muted>${s.account_id}</span></div>
   <div class=row><span class=k>type</span><span>${s.strategy_type}</span></div>
   <div class=row><span class=k>risk</span><span>${(s.risk_pct*100).toFixed(2)}%</span></div>
   <div class=row><span class=k>balance</span><span>${bal}</span></div>
   <div class=row><span class=k>daily P&L</span><span class="${pnl>=0?'pos':'neg'}">£${(pnl||0).toFixed(2)}</span></div>
   <div class=row><span class=k>total P&L</span><span class="${cum>=0?'pos':'neg'}">£${(cum||0).toFixed(2)}</span></div>
   <div class=row><span class=k>max DD</span><span>${(s.max_drawdown_pct||0).toFixed(1)}%</span></div>
   <div class=row><span class=k>position</span><span>${ot}</span></div>
   <div class=actions>
    ${s.enabled?`<button onclick="act('disable','${s.name}')">Stop</button>`:`<button onclick="act('enable','${s.name}')">Start</button>`}
    ${s.paused?`<button onclick="act('unpause','${s.name}')">Unpause</button>`:`<button onclick="act('pause','${s.name}')">Pause</button>`}
    <button onclick='openEdit(${JSON.stringify(s)})'>Edit</button>
    <button class=danger onclick="del('${s.name}')">Delete</button>
   </div>
   <div class=updated>updated ${s.stale_seconds!=null?s.stale_seconds+'s ago':'never'}</div>
  </div>`;
 }
}
function renderParams(pre){
 const t=document.getElementById('f_type').value, box=document.getElementById('paramfields');
 box.innerHTML=''; (SCHEMAS[t]||[]).forEach(p=>{
  const v=pre&&pre[p.key]!=null?pre[p.key]:(p.default!=null?p.default:'');
  box.innerHTML+=`<label>${p.label}<input id="p_${p.key}" value="${v}"></label>`;
 });
}
function openAdd(){EDIT=null;document.getElementById('ftitle').textContent='Add strategy';
 ['name','instrument','account','risk','dailyloss','dd','baseline'].forEach(x=>document.getElementById('f_'+x).value='');
 document.getElementById('f_dailyloss').value='0.04';document.getElementById('f_dd').value='0.30';
 document.getElementById('f_baseline').value='10000';document.getElementById('f_enabled').checked=false;
 document.getElementById('f_name').disabled=false;document.getElementById('ferr').textContent='';
 renderParams();document.getElementById('modal').classList.add('show');}
function openEdit(s){EDIT=s.name;document.getElementById('ftitle').textContent='Edit '+s.name;
 document.getElementById('f_name').value=s.name;document.getElementById('f_name').disabled=true;
 document.getElementById('f_type').value=s.strategy_type;
 document.getElementById('f_instrument').value=s.instrument;
 document.getElementById('f_account').value=s.account_id;
 document.getElementById('f_risk').value=s.risk_pct;
 document.getElementById('f_enabled').checked=s.enabled;
 document.getElementById('f_dailyloss').value='0.04';document.getElementById('f_dd').value='0.30';
 document.getElementById('f_baseline').value='10000';document.getElementById('ferr').textContent='';
 renderParams(s.params);document.getElementById('modal').classList.add('show');}
function closeModal(){document.getElementById('modal').classList.remove('show')}
async function save(){
 const t=document.getElementById('f_type').value, params={};
 (SCHEMAS[t]||[]).forEach(p=>{params[p.key]=document.getElementById('p_'+p.key).value});
 const body={name:document.getElementById('f_name').value,strategy_type:t,
  instrument:document.getElementById('f_instrument').value,
  account_id:document.getElementById('f_account').value,
  risk_pct:document.getElementById('f_risk').value,
  max_daily_loss_pct:document.getElementById('f_dailyloss').value,
  max_drawdown_pct:document.getElementById('f_dd').value,
  baseline_equity:document.getElementById('f_baseline').value,
  enabled:document.getElementById('f_enabled').checked,params:params};
 const r=await fetch('/api/save',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 const j=await r.json();
 if(j.ok){closeModal();load()}else{document.getElementById('ferr').textContent=j.error||'Error'}
}
async function act(a,name){await fetch('/api/'+a+'/'+name,{method:'POST'});load()}
async function del(name){if(!confirm('Delete '+name+'? This removes the config.'))return;
 const r=await fetch('/api/delete/'+name,{method:'POST'});const j=await r.json();
 if(!j.ok)alert(j.error||'Error');load()}
load();setInterval(load,10000);
</script></body></html>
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


DETAIL_PAGE = """
<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>{{name}} - ApexAlgo</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
body{font-family:system-ui,sans-serif;background:#0d1117;color:#e6edf3;margin:0;padding:16px}
a{color:#58a6ff;text-decoration:none}.back{font-size:13px}
h1{font-size:20px;margin:8px 0 4px}.sub{color:#8b949e;font-size:13px;margin-bottom:16px}
.wrap{display:grid;gap:14px;grid-template-columns:1fr 1fr}
.card{background:#161b22;border:1px solid #30363d;border-radius:8px;padding:16px}
.full{grid-column:1/-1}
.statgrid{display:grid;grid-template-columns:1fr 1fr;gap:8px 20px}
.stat{display:flex;justify-content:space-between;font-size:13px;padding:3px 0;border-bottom:1px solid #21262d}
.k{color:#8b949e}.pos{color:#3fb950}.neg{color:#f85149}
table{width:100%;border-collapse:collapse;font-size:12px}
th,td{text-align:right;padding:5px 8px;border-bottom:1px solid #21262d}
th:first-child,td:first-child{text-align:left}
th{color:#8b949e;font-weight:500}
.empty{color:#8b949e;padding:20px;text-align:center}
h3{font-size:14px;margin:0 0 10px}
</style></head><body>
<a class=back href="/">&larr; back</a>
<h1 id=title>{{name}}</h1>
<div class=sub id=sub></div>
<div id=content></div>
<script>
const NAME="{{name}}";
function money(v){return (v<0?'-':'')+'£'+Math.abs(v).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2})}
function cls(v){return v>=0?'pos':'neg'}
async function load(){
 const r=await fetch('/api/stats/'+NAME); if(r.status==401){location='/login';return}
 const d=await r.json(); const s=d.stats;
 document.getElementById('sub').textContent=`${d.config.instrument} · ${d.config.account_id} · ${d.config.strategy_type} · risk ${(d.config.risk_pct*100).toFixed(2)}%`;
 const c=document.getElementById('content');
 if(!s||!s.trades){c.innerHTML='<div class="card full empty">No trades yet. Stats appear once this strategy has traded.</div>';return}
 c.innerHTML=`
 <div class=wrap>
  <div class=card><h3>Performance</h3><div class=statgrid>
   <div class=stat><span class=k>Trades</span><span>${s.trades}</span></div>
   <div class=stat><span class=k>Win rate</span><span>${s.win_rate}%</span></div>
   <div class=stat><span class=k>Total P&L</span><span class="${cls(s.total_pnl)}">${money(s.total_pnl)}</span></div>
   <div class=stat><span class=k>Gain</span><span class="${cls(s.gain_pct)}">${s.gain_pct}%</span></div>
   <div class=stat><span class=k>Profit factor</span><span>${s.profit_factor??'-'}</span></div>
   <div class=stat><span class=k>Expectancy</span><span class="${cls(s.expectancy)}">${money(s.expectancy)}</span></div>
   <div class=stat><span class=k>Avg win</span><span class=pos>${money(s.avg_win)}</span></div>
   <div class=stat><span class=k>Avg loss</span><span class=neg>${money(s.avg_loss)}</span></div>
   <div class=stat><span class=k>Best</span><span class=pos>${money(s.best)}</span></div>
   <div class=stat><span class=k>Worst</span><span class=neg>${money(s.worst)}</span></div>
   <div class=stat><span class=k>Max drawdown</span><span>${s.max_drawdown}%</span></div>
   <div class=stat><span class=k>Current streak</span><span class="${cls(s.streak)}">${s.streak>0?s.streak+' W':Math.abs(s.streak)+' L'}</span></div>
   <div class=stat><span class=k>Longs won</span><span>${s.longs_won}/${s.longs} (${s.long_wr}%)</span></div>
   <div class=stat><span class=k>Shorts won</span><span>${s.shorts_won}/${s.shorts} (${s.short_wr}%)</span></div>
  </div></div>
  <div class=card><h3>Equity curve</h3><canvas id=eqchart height=180></canvas></div>
  <div class="card full"><h3>Monthly</h3><canvas id=mochart height=90></canvas></div>
  <div class="card full"><h3>Recent trades</h3>
   <table><thead><tr><th>Date</th><th>Dir</th><th>Entry</th><th>Exit</th><th>Units</th><th>P&L</th><th>Result</th></tr></thead>
   <tbody>${s.recent.map(t=>`<tr><td>${t.date}</td><td>${t.direction}</td><td>${t.entry.toFixed(2)}</td><td>${t.exit.toFixed(2)}</td><td>${t.units}</td><td class="${cls(t.pnl)}">${money(t.pnl)}</td><td>${t.result}</td></tr>`).join('')}</tbody></table>
  </div>
 </div>`;
 new Chart(document.getElementById('eqchart'),{type:'line',
  data:{labels:s.equity.map((_,i)=>i),datasets:[{data:s.equity,borderColor:'#58a6ff',
   fill:true,backgroundColor:'rgba(88,166,255,.08)',pointRadius:0,borderWidth:2,tension:.1}]},
  options:{plugins:{legend:{display:false}},scales:{x:{display:false},
   y:{ticks:{color:'#8b949e'},grid:{color:'#21262d'}}}}});
 new Chart(document.getElementById('mochart'),{type:'bar',
  data:{labels:s.monthly.map(m=>m.month),datasets:[{data:s.monthly.map(m=>m.pct),maxBarThickness:80,
   backgroundColor:s.monthly.map(m=>m.pct>=0?'#3fb950':'#f85149')}]},
  options:{plugins:{legend:{display:false}},scales:{x:{ticks:{color:'#8b949e'},grid:{display:false}},
   y:{ticks:{color:'#8b949e',callback:v=>v+'%'},grid:{color:'#21262d'}}}}});
}
load();
</script></body></html>
"""


@app.route("/strategy/<name>")
@login_required
def strategy_detail(name):
    if name not in read_configs():
        abort(404)
    return render_template_string(DETAIL_PAGE, name=name)



@app.route("/")
@login_required
def index():
    return render_template_string(PAGE)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT)
