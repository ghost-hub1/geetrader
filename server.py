"""
GeeTools Trader v4.0 — Dashboard Web Server
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Serves the dashboard HTML and the live dashboard.json data file.
Runs in a background thread — auto-started by bot.py.

Endpoints:
  GET /                    → dashboard.html
  GET /data/dashboard.json → live bot state
  GET /data/trades.json    → trade history
"""

import os
import json
from flask import Flask, send_file, jsonify, Response, request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DASH_HTML = os.path.join(BASE_DIR, "dashboard.html")

app = Flask(__name__)

@app.route("/")
def index():
    return send_file(DASH_HTML)

@app.route("/data/dashboard.json")
def dashboard_json():
    path = os.path.join(DATA_DIR, "dashboard.json")
    if not os.path.exists(path):
        return jsonify({"error": "not ready yet"}), 404
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read()
    return Response(raw, mimetype="application/json",
                    headers={"Cache-Control": "no-cache, no-store"})

@app.route("/data/trades.json")
def trades_json():
    path = os.path.join(DATA_DIR, "trades.json")
    if not os.path.exists(path):
        return jsonify([]), 200
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read()
    return Response(raw, mimetype="application/json",
                    headers={"Cache-Control": "no-cache, no-store"})


# Forex pairs we handle via exchangerate/fallback
FOREX_SYMBOLS = {"EUR_USD","GBP_USD","USD_JPY","AUD_USD","GBP_JPY","XAU_USD",
                 "EURUSD","GBPUSD","USDJPY","AUDUSD","GBPJPY","XAUUSD"}

@app.route("/candles/<symbol>")
def candle_proxy(symbol):
    """
    Proxy candle requests server-side to avoid CORS restrictions.
    - Crypto symbols (BTCUSDT etc) → Bybit public API
    - Forex symbols (GBP_USD etc)  → Frankfurter/exchangerate public API
      Returns Bybit-compatible format so dashboard renders identically.
    """
    import requests as _req
    interval = request.args.get("interval", "5")
    limit    = int(request.args.get("limit", "60"))
    norm_sym = symbol.replace("_","").replace("/","").upper()
    headers  = {"User-Agent": "GeeTools-Trader/3.0"}
    cors     = {"Cache-Control": "no-cache", "Access-Control-Allow-Origin": "*"}

    # ── Crypto path (Bybit) ────────────────────────────────────────────────
    if norm_sym not in FOREX_SYMBOLS and "_" not in symbol:
        url = (f"https://api.bybit.com/v5/market/kline"
               f"?category=spot&symbol={norm_sym}&interval={interval}&limit={limit}")
        try:
            r = _req.get(url, timeout=12, headers=headers)
            return Response(r.content, mimetype="application/json", headers=cors)
        except Exception as e:
            return jsonify({"retCode": -1, "retMsg": str(e)}), 502

    # ── Forex path (Frankfurter free API → simulate OHLC from daily closes) ─
    try:
        # Determine base/quote from symbol
        s = symbol.replace("_","").upper()
        if s == "XAUUSD":
            base, quote = "XAU", "USD"
        elif len(s) == 6:
            base, quote = s[:3], s[3:]
        else:
            return jsonify({"retCode": -1, "retMsg": "Unknown forex symbol"}), 400

        from datetime import datetime as _dt, timedelta as _td
        end_dt   = _dt.utcnow()
        start_dt = end_dt - _td(days=max(limit, 60))
        url = (f"https://api.frankfurter.app/{start_dt.strftime('%Y-%m-%d')}.."
               f"{end_dt.strftime('%Y-%m-%d')}?from={base}&to={quote}")
        r = _req.get(url, timeout=12, headers=headers)
        data = r.json()
        rates = data.get("rates", {})
        if not rates:
            return jsonify({"retCode": -1, "retMsg": "No forex data"}), 404

        # Build Bybit-compatible list: [ts, open, high, low, close, volume]
        # Simulate OHLC from closes: add small ±0.1% variance
        import random as _rnd
        candles = []
        dates   = sorted(rates.keys())[-limit:]
        closes  = [rates[d].get(quote, 0) for d in dates]
        for i, (d, c) in enumerate(zip(dates, closes)):
            ts  = int(_dt.strptime(d, "%Y-%m-%d").timestamp() * 1000)
            prev = closes[i-1] if i > 0 else c
            o   = round(prev, 5)
            hi  = round(max(o, c) * (1 + _rnd.uniform(0, 0.0008)), 5)
            lo  = round(min(o, c) * (1 - _rnd.uniform(0, 0.0008)), 5)
            candles.append([str(ts), str(o), str(hi), str(lo), str(round(c,5)), "1000"])

        candles.reverse()  # newest first (Bybit format)
        result = {"retCode": 0, "result": {"list": candles}}
        return Response(json.dumps(result), mimetype="application/json", headers=cors)

    except Exception as e:
        return jsonify({"retCode": -1, "retMsg": str(e)}), 502

@app.route("/command", methods=["POST"])
def post_command():
    """
    Receive commands from the dashboard and write to commands.json.
    The bot polls this file every loop and acts on pending commands.
    Commands: close_trade, force_scan, set_risk, cycle_style,
    cycle_market_mode, cycle_schedule, toggle_pause  # extended by patch v21
    """
    from flask import request as _req
    cmd  = _req.json or {}
    path = os.path.join(DATA_DIR, "commands.json")
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(path, "w") as f:
        json.dump({"command": cmd.get("command"), "params": cmd.get("params", {}),
                   "timestamp": __import__('time').time()}, f)
    return jsonify({"ok": True, "command": cmd.get("command")})


@app.route("/command", methods=["GET"])
def get_command():
    """Bot calls this to check for pending commands, then clears them."""
    path = os.path.join(DATA_DIR, "commands.json")
    if not os.path.exists(path):
        return jsonify({"command": None})
    with open(path, "r") as f:
        data = json.load(f)
    # Clear after reading
    os.remove(path)
    return jsonify(data)


def start(port: int = 5050):
    """Start the server — call this in a daemon thread."""
    import logging
    log = logging.getLogger("werkzeug")
    log.setLevel(logging.ERROR)   # suppress Flask request logs
    app.run(host="0.0.0.0", port=port, debug=False,
            use_reloader=False, threaded=True)
