"""
Web dashboard for the Nifty bot — monitor + start/stop.

- Password login (config.DASHBOARD_PASSWORD, from .env).
- Reads state.json (bot likhta hai) for live status/position/P&L.
- Groww account (margin/positions) best-effort live fetch.
- Start/Stop bot via `sudo systemctl start/stop <BOT_SERVICE>` (Linux server).

Chalane ke liye:  python dashboard.py
⚠️ Public URL par password plain-HTTP me jaata hai — HTTPS reverse proxy (Caddy/nginx)
   ke peeche rakhein. DEPLOY.md dekhein.
"""
import hmac
import json
import os
import subprocess
import time

from flask import Flask, request, session, redirect, url_for, jsonify, render_template_string, abort

import config

_HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(_HERE, "state.json")
TRADES_PATH = os.path.join(_HERE, "trades.jsonl")
STALE_SEC = 30            # state itne sec purana ho to bot ko "stale/stopped" maano

app = Flask(__name__)
app.secret_key = config.DASHBOARD_SECRET or os.urandom(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  PERMANENT_SESSION_LIFETIME=8 * 3600)

_login_fails = {}         # ip -> (count, until_ts) — simple brute-force lockout
_acct_cache = {"ts": 0, "data": None}
_groww = None


# ---------------- auth ----------------
def _authed():
    return session.get("auth") is True


def _check_password(pw):
    want = config.DASHBOARD_PASSWORD or ""
    return bool(want) and hmac.compare_digest(pw, want)


def require_auth():
    if not _authed():
        abort(401)


# ---------------- data ----------------
def read_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            s = json.load(f)
    except Exception:
        return None
    # freshness
    try:
        from datetime import datetime
        upd = datetime.fromisoformat(s.get("updated"))
        age = (datetime.now(upd.tzinfo) - upd).total_seconds()
    except Exception:
        age = None
    s["_age_sec"] = round(age) if age is not None else None
    s["_alive"] = bool(s.get("running")) and age is not None and age < STALE_SEC
    return s


def read_trades(n=20):
    try:
        with open(TRADES_PATH, encoding="utf-8") as f:
            lines = f.readlines()[-n:]
        return [json.loads(x) for x in lines][::-1]
    except Exception:
        return []


def account(ttl=10):
    """Best-effort Groww margin + positions (cached). Fail -> None."""
    global _groww
    if time.time() - _acct_cache["ts"] < ttl and _acct_cache["data"] is not None:
        return _acct_cache["data"]
    try:
        from groww_client import Groww
        if _groww is None:
            _groww = Groww()
        g = _groww.g
        margin = g.get_available_margin_details()
        pos = g.get_positions_for_user()
        data = {"clear_cash": margin.get("clear_cash"),
                "margin_used": margin.get("net_margin_used"),
                "positions": pos.get("positions", [])}
        _acct_cache.update(ts=time.time(), data=data)
        return data
    except Exception as e:
        _groww = None  # force re-login next time (token expiry etc.)
        return {"error": str(e)}


# ---------------- routes ----------------
@app.route("/login", methods=["GET", "POST"])
def login():
    ip = request.remote_addr or "?"
    cnt, until = _login_fails.get(ip, (0, 0))
    locked = time.time() < until
    err = ""
    if request.method == "POST":
        if locked:
            err = "Bahut galat tries — thodi der baad try karein."
        elif _check_password(request.form.get("password", "")):
            session.permanent = True
            session["auth"] = True
            _login_fails.pop(ip, None)
            return redirect(url_for("index"))
        else:
            cnt += 1
            _login_fails[ip] = (cnt, time.time() + (60 if cnt >= 5 else 0))
            err = "Galat password."
    return render_template_string(LOGIN_HTML, err=err, locked=locked)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
def index():
    if not _authed():
        return redirect(url_for("login"))
    if not config.DASHBOARD_PASSWORD:
        return "DASHBOARD_PASSWORD .env me set nahi hai — dashboard band.", 503
    return render_template_string(DASH_HTML, csrf=_csrf())


def _csrf():
    tok = session.get("csrf")
    if not tok:
        tok = os.urandom(16).hex()
        session["csrf"] = tok
    return tok


@app.route("/api/status")
def api_status():
    require_auth()
    return jsonify(state=read_state(), trades=read_trades(), account=account(),
                   service=config.BOT_SERVICE)


@app.route("/control", methods=["POST"])
def control():
    require_auth()
    if request.form.get("csrf") != session.get("csrf"):
        abort(400, "bad csrf")
    action = request.form.get("action")
    if action not in ("start", "stop"):
        abort(400, "bad action")
    try:
        r = subprocess.run(["sudo", "systemctl", action, config.BOT_SERVICE],
                           capture_output=True, text=True, timeout=120)
        ok = r.returncode == 0
        msg = (r.stderr or r.stdout or "").strip() or ("done" if ok else "failed")
    except Exception as e:
        ok, msg = False, str(e)
    return jsonify(ok=ok, action=action, msg=msg)


# ---------------- templates ----------------
LOGIN_HTML = """<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<title>Bot login</title><style>
body{background:#0f1115;color:#e6e6e6;font-family:system-ui,sans-serif;display:grid;place-items:center;height:100vh;margin:0}
form{background:#1a1d24;padding:28px;border-radius:12px;width:280px;box-shadow:0 8px 30px #0008}
h2{margin:0 0 16px}input{width:100%;padding:10px;border-radius:8px;border:1px solid #333;background:#0f1115;color:#fff;box-sizing:border-box}
button{width:100%;margin-top:12px;padding:10px;border:0;border-radius:8px;background:#2d6cdf;color:#fff;font-weight:600;cursor:pointer}
.err{color:#ff6b6b;font-size:13px;margin-top:10px;min-height:16px}</style>
<form method=post><h2>🤖 Nifty Bot</h2>
<input type=password name=password placeholder="Password" autofocus>
<button>Login</button><div class=err>{{err}}</div></form>"""

DASH_HTML = """<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<title>Nifty Bot Dashboard</title><style>
body{background:#0f1115;color:#e6e6e6;font-family:system-ui,sans-serif;margin:0;padding:16px;max-width:900px;margin:auto}
h1{font-size:18px}.row{display:flex;flex-wrap:wrap;gap:12px}
.card{background:#1a1d24;border-radius:12px;padding:14px 16px;flex:1;min-width:150px}
.k{color:#8b93a7;font-size:12px}.v{font-size:20px;font-weight:700;margin-top:2px}
.pill{display:inline-block;padding:2px 10px;border-radius:999px;font-size:12px;font-weight:700}
.on{background:#143d2b;color:#49d98a}.off{background:#3d1414;color:#ff6b6b}
.paper{background:#143a4d;color:#49c7d9}.live{background:#4d2a14;color:#ffb067}
table{width:100%;border-collapse:collapse;margin-top:8px;font-size:13px}
td,th{padding:6px 8px;border-bottom:1px solid #262a33;text-align:left}
.pos{color:#49d98a}.neg{color:#ff6b6b}
button{padding:9px 16px;border:0;border-radius:8px;color:#fff;font-weight:600;cursor:pointer}
.start{background:#1f8a4c}.stop{background:#c0392b}.muted{color:#8b93a7;font-size:12px}
a{color:#6ea8fe}</style>
<h1>🤖 Nifty Bot Dashboard <span id=mode class=pill></span> <span id=run class=pill></span>
 <a href="/logout" style="float:right;font-size:13px">logout</a></h1>
<div class=row>
 <div class=card><div class=k>Aaj P&L</div><div class="v" id=pnl>—</div></div>
 <div class=card><div class=k>Trades</div><div class="v" id=tr>—</div></div>
 <div class=card><div class=k>Loss budget bacha</div><div class="v" id=bud>—</div></div>
 <div class=card><div class=k>Clear cash</div><div class="v" id=cash>—</div></div>
</div>
<div class=card style="margin-top:12px"><div class=k>Open position</div><div id=pos>—</div></div>
<div class=card style="margin-top:12px">
 <button class=start onclick="ctl('start')">▶ Start bot</button>
 <button class=stop onclick="ctl('stop')">■ Stop bot</button>
 <span class=muted id=ctlmsg></span></div>
<div class=card style="margin-top:12px"><div class=k>Last signal</div><div id=sig>—</div></div>
<div class=card style="margin-top:12px"><div class=k>Recent trades</div><div id=trades></div></div>
<p class=muted id=upd></p>
<script>
const csrf="{{csrf}}";
const money=x=>x==null?"—":"₹"+Number(x).toLocaleString('en-IN');
const cls=x=>x>0?'pos':(x<0?'neg':'');
async function tick(){
 let r; try{r=await (await fetch('/api/status')).json();}catch(e){return;}
 if(r===null) return;
 const s=r.state;
 const mode=document.getElementById('mode');
 const run=document.getElementById('run');
 if(!s){document.getElementById('upd').textContent='state.json nahi mila — bot kabhi chala hi nahi?';return;}
 mode.textContent=s.mode; mode.className='pill '+(s.mode=='PAPER'?'paper':'live');
 run.textContent=s._alive?'RUNNING':'STOPPED'; run.className='pill '+(s._alive?'on':'off');
 document.getElementById('pnl').innerHTML='<span class="'+cls(s.day_pnl)+'">'+money(s.day_pnl)+'</span>';
 document.getElementById('tr').textContent=s.trades+' / '+s.max_trades;
 document.getElementById('bud').textContent=money(s.remaining_budget);
 const a=r.account||{};
 document.getElementById('cash').textContent=a.error?'—':money(a.clear_cash);
 const p=s.position;
 document.getElementById('pos').innerHTML = p ?
   (p.side+' '+p.symbol+' ×'+p.qty+'<br>Entry ₹'+p.entry+' | SL ₹'+p.sl+' | Target ₹'+p.target+
    '<br>LTP '+(p.ltp==null?'—':'₹'+p.ltp)+' | uP&L <span class="'+cls(p.upnl)+'">'+money(p.upnl)+'</span>'+
    (p.trailed?' | 🔒 trailed':'')) : '<span class=muted>koi position nahi</span>';
 const sg=s.last_signal;
 document.getElementById('sig').innerHTML = sg ? (sg.time+' — '+(sg.side||'no signal')+'<br><span class=muted>'+(sg.reason||'')+'</span>') : '—';
 const tb=r.trades||[];
 document.getElementById('trades').innerHTML = tb.length ? ('<table><tr><th>Time</th><th>Side</th><th>Symbol</th><th>Exit</th><th>P&L</th></tr>'+
   tb.map(t=>'<tr><td>'+(t.time||'').slice(11,16)+'</td><td>'+t.side+'</td><td>'+t.symbol+'</td><td>'+t.reason+'</td><td class="'+cls(t.pnl)+'">'+money(t.pnl)+'</td></tr>').join('')+'</table>') : '<span class=muted>abhi koi trade nahi</span>';
 document.getElementById('upd').textContent='updated '+(s._age_sec==null?'?':s._age_sec+'s ago')+' • service '+r.service;
}
async function ctl(action){
 if(action=='stop' && !confirm('Bot stop karein? Khuli position square-off ho jayegi.')) return;
 document.getElementById('ctlmsg').textContent='...';
 const fd=new FormData(); fd.append('action',action); fd.append('csrf',csrf);
 try{const r=await (await fetch('/control',{method:'POST',body:fd})).json();
   document.getElementById('ctlmsg').textContent=(r.ok?'✓ ':'✗ ')+action+': '+r.msg;}
 catch(e){document.getElementById('ctlmsg').textContent='error';}
 setTimeout(tick,1500);
}
tick(); setInterval(tick,3000);
</script>"""


if __name__ == "__main__":
    if not config.DASHBOARD_PASSWORD:
        raise SystemExit("DASHBOARD_PASSWORD .env me set karein (dashboard iske bina nahi chalega).")
    print(f"Dashboard http://{config.DASHBOARD_HOST}:{config.DASHBOARD_PORT}  (service: {config.BOT_SERVICE})")
    app.run(host=config.DASHBOARD_HOST, port=config.DASHBOARD_PORT)
