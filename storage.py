"""
GeeTools Trader v4.0 — Storage
Handles all data persistence: trades, stats, signals, dashboard, equity
"""
import json
import csv
import os
from typing import List, Dict, Any
from datetime import datetime
import logger as log

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
os.makedirs(DATA_DIR, exist_ok=True)

TRADES_JSON    = os.path.join(DATA_DIR, "trades.json")
TRADES_CSV     = os.path.join(DATA_DIR, "trades.csv")
STATS_JSON     = os.path.join(DATA_DIR, "stats.json")
SIGNALS_JSON   = os.path.join(DATA_DIR, "signals.json")
EQUITY_JSON    = os.path.join(DATA_DIR, "equity.json")
DASHBOARD_JSON = os.path.join(DATA_DIR, "dashboard.json")

_trades:    List[Dict] = []
_signals:   List[Dict] = []
_dashboard: Dict       = {}   # added by patch — live in-memory snapshot


def load_trades() -> List[Dict]:
    global _trades
    if os.path.exists(TRADES_JSON):
        try:
            with open(TRADES_JSON) as f:
                _trades = json.load(f)
        except Exception as e:
            log.errors.error(f"Failed to load trades: {e}")
            _trades = []
    return _trades


def save_trade(trade: Dict):
    _trades.append(trade)
    _write_json(TRADES_JSON, _trades)
    _write_csv(trade)
    log.trades.info(
        f"{trade['result']} | {trade['direction']} | "
        f"entry={trade['entry']} exit={trade['exit']} "
        f"pnl={trade['pnl']:+.2f} bal={trade['balance_after']:.2f}"
    )


def save_signal(signal: Dict):
    _signals.append(signal)
    if len(_signals) > 200:
        _signals.pop(0)
    _write_json(SIGNALS_JSON, _signals[-50:])


def save_stats(stats: Dict):
    _write_json(STATS_JSON, stats)


def save_equity(curve: List[Dict]):
    _write_json(EQUITY_JSON, curve)


def save_dashboard(data: Dict):
    global _dashboard
    _dashboard = data          # added by patch — keep latest snapshot in memory
    _write_json(DASHBOARD_JSON, data)


def get_dashboard() -> Dict:
    """Added by patch. Returns the most recent dashboard snapshot
    (same data the console/dashboard.html show) for use by Telegram
    /status and anything else that wants live bot context."""
    if _dashboard:
        return dict(_dashboard)
    if os.path.exists(DASHBOARD_JSON):
        try:
            with open(DASHBOARD_JSON) as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def get_trades() -> List[Dict]:
    return list(_trades)


RUNTIME_JSON = os.path.join(DATA_DIR, "runtime_state.json")  # added by patch v3

_RUNTIME_DEFAULTS = {
    "scalp_enabled": None,       # None = use config.yaml default
    "schedule_mode": None,       # None = use config.yaml default
    "paused": False,
    "daily_date": None,
    "daily_gain": 0.0,
    "daily_loss": 0.0,
    "daily_cap_notified": False,
}


def load_runtime_state() -> dict:
    """Added by patch v3. Persists live-toggleable settings (scalp mode,
    schedule mode, pause state) and today's daily cap counters across
    restarts — important once running unattended on a server."""
    merged = dict(_RUNTIME_DEFAULTS)
    if os.path.exists(RUNTIME_JSON):
        try:
            with open(RUNTIME_JSON) as f:
                merged.update(json.load(f))
        except Exception as e:
            log.errors.error(f"Failed to load runtime state: {e}")
    return merged


def save_runtime_state(state: dict):
    """Added by patch v3."""
    _write_json(RUNTIME_JSON, state)


def resolve_balance(start_balance: float) -> float:
    """Added by patch v2. Single source of truth for current balance:
    start_balance + sum of ALL recorded trade P&L. Always recomputed fresh
    (never trusted from a single stored field), so it self-heals any drift
    and stays identical everywhere (console, Telegram, dashboard, stats)."""
    try:
        trades = get_trades()
        return round(start_balance + sum(t.get("pnl", 0.0) for t in trades), 2)
    except Exception:
        return start_balance


def _write_json(path: str, data: Any):
    try:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=2, default=str)
        os.replace(tmp, path)
    except Exception as e:
        log.errors.error(f"Failed writing {path}: {e}")


def _write_csv(trade: Dict):
    exists = os.path.exists(TRADES_CSV)
    try:
        with open(TRADES_CSV, "a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(trade.keys()))
            if not exists:
                writer.writeheader()
            writer.writerow(trade)
    except Exception as e:
        log.errors.error(f"Failed writing CSV: {e}")


# Populate _trades on import
load_trades()
