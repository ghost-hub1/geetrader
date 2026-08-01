#!/usr/bin/env python3
"""
GeeTools Trader — Patch: Daily-loss reset, symbol exclusion, per-symbol stats
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder:

    python apply_patch_daily_reset_and_exclusion.py

Traced your exact screenshots. Two real, distinct findings:

1. THE RESET GAP: /reset only ever cleared the consecutive-loss counter.
   Your bot has TWO SEPARATE daily-loss circuit breakers stacked on top of
   that (a percentage-of-balance check and a risk-multiple check, both in
   can_trade()) — your /today screenshot's "$203.14 / $202.12 (100%)"
   matches the second one exactly. Neither had a manual reset at all, so
   /reset "worked" (cleared the consecutive-loss block) while trading
   stayed blocked by the completely separate daily cap — explaining
   exactly what you saw. Fixed by adding a reset that clears both (they
   share the same underlying daily_loss counter, so one fix covers both).

2. THE GOLD TRADES: confirmed from your screenshots this was NOT a
   breakeven failure. Both losing XAU/USD trades closed at EXACTLY their
   original stop-loss price (not a breakeven-adjusted one) — meaning
   price moved against the position from the start both times, so
   breakeven never got a chance to arm. The real question is why the
   signal engine opened an identical SELL (same entry, same stop) 21
   seconds after the first one stopped out. That's a genuine pattern
   worth investigating with real data, not a quick code fix — so this
   patch adds the tools to actually do that:
     - Symbol exclusion: turn off any symbol (like XAU/USD) immediately,
       from Telegram, without editing files.
     - Per-symbol stats (/symbols): win rate, PF, and P&L broken down by
       symbol, so you can see whether Gold is actually your worst
       performer or just what you remember most vividly.

Every touched file is backed up first as <file>.bak_<timestamp>.
Safe to re-run — already-applied edits are detected and skipped.
"""
import os
import shutil
import sys
from datetime import datetime

STAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
ROOT = os.path.dirname(os.path.abspath(__file__))

FAILURES = []
APPLIED  = []
SKIPPED  = []


def backup(path):
    shutil.copy2(path, f"{path}.bak_{STAMP}")


def read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def write(path, content):
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def patch_file(filename, edits, marker):
    path = os.path.join(ROOT, filename)
    if not os.path.exists(path):
        FAILURES.append(f"{filename}: file not found in {ROOT}")
        return

    content = read(path)
    if marker in content:
        SKIPPED.append(f"{filename}: already patched, skipping")
        return

    backup(path)
    working = content
    for old, new, label in edits:
        if old not in working:
            FAILURES.append(f"{filename}: could not find anchor for '{label}' — skipped this edit.")
            continue
        working = working.replace(old, new, 1)

    if working == content:
        FAILURES.append(f"{filename}: no edits applied (all anchors missing)")
        return

    write(path, working)
    APPLIED.append(filename)


# ─────────────────────────────────────────────────────────────────────────
# 1. config.yaml — excluded_symbols list
# ─────────────────────────────────────────────────────────────────────────
def patch_config_yaml():
    edits = [
        (
            "market_mode: both   # both | crypto_only | forex_only\n",

            "market_mode: both   # both | crypto_only | forex_only\n"
            "\n"
            "# --- Symbol exclusion (added) -------------------------------------------\n"
            "# Symbols listed here are skipped entirely (not scanned, not traded).\n"
            "# Toggle via Telegram /exclude and /include, or edit this list directly.\n"
            "excluded_symbols: []\n",

            "excluded_symbols config",
        ),
    ]
    patch_file("config.yaml", edits, marker="Symbol exclusion (added)")


def patch_config_py():
    edits = [
        (
            "watchlist: list = _cfg.get(\"watchlist\", [\"BTCUSDT\"])\n",

            "watchlist: list = _cfg.get(\"watchlist\", [\"BTCUSDT\"])\n"
            "excluded_symbols: list = _cfg.get(\"excluded_symbols\", [])  # added\n",

            "expose excluded_symbols as module attribute",
        ),
    ]
    patch_file("config.py", edits, marker="excluded_symbols: list = _cfg.get(\"excluded_symbols\", [])")


# ─────────────────────────────────────────────────────────────────────────
# 2. risk.py — daily-loss reset mechanism
# ─────────────────────────────────────────────────────────────────────────
def patch_risk_py():
    edits = [
        (
            "        self.daily_loss          = 0.0\n"
            "        self.daily_gain          = 0.0\n"
            "        self.daily_date          = date.today()\n",

            "        self.daily_loss          = 0.0\n"
            "        self.daily_gain          = 0.0\n"
            "        self.daily_date          = date.today()\n"
            "        self.daily_loss_reset_at = None  # added — manual override for the daily-loss cap\n",

            "init daily_loss_reset_at field",
        ),
        (
            "    def can_trade(self) -> Tuple[bool, str]:\n"
            "        self._reset_daily_if_needed()\n"
            "        cfg = config.risk\n"
            "        max_daily_loss = self.balance * (cfg.max_daily_loss / 100)\n"
            "\n"
            "        if self.daily_loss >= max_daily_loss:\n"
            "            return False, f\"Daily loss limit hit (${self.daily_loss:.2f} / ${max_daily_loss:.2f})\"\n",

            "    def can_trade(self) -> Tuple[bool, str]:\n"
            "        self._reset_daily_if_needed()\n"
            "        self._apply_scheduled_daily_reset()  # added — checked before either daily-cap gate below\n"
            "        cfg = config.risk\n"
            "        max_daily_loss = self.balance * (cfg.max_daily_loss / 100)\n"
            "\n"
            "        if self.daily_loss >= max_daily_loss:\n"
            "            return False, f\"Daily loss limit hit (${self.daily_loss:.2f} / ${max_daily_loss:.2f})\"\n",

            "call scheduled daily reset check in can_trade",
        ),
        (
            "    def reset_consecutive_losses(self, when: str = \"now\"):\n",

            "    def _apply_scheduled_daily_reset(self):\n"
            "        \"\"\"Added. Clears self.daily_loss if a manual reset was scheduled and\n"
            "        its time has arrived. Since BOTH daily-cap checks in can_trade() (the\n"
            "        percentage-based one and check_daily_cap()'s risk-multiple one) read\n"
            "        this same counter, clearing it here covers both at once.\"\"\"\n"
            "        if self.daily_loss_reset_at and datetime.now() >= self.daily_loss_reset_at:\n"
            "            log.runtime.info(\"[Risk] Daily loss cap cleared via scheduled manual reset\")\n"
            "            self.daily_loss = 0.0\n"
            "            self.daily_loss_reset_at = None\n"
            "            self._persist_state()\n"
            "\n"
            "    def reset_daily_loss(self, when: str = \"now\"):\n"
            "        \"\"\"Added. Manual override for the daily-loss cap (covers both the\n"
            "        percentage-based and risk-multiple gates, since they share this same\n"
            "        counter). when: 'now', 'tomorrow', or a number of hours.\"\"\"\n"
            "        if when == \"now\":\n"
            "            self.daily_loss = 0.0\n"
            "            self.daily_loss_reset_at = None\n"
            "            log.runtime.info(\"[Risk] Daily loss cap reset immediately (manual)\")\n"
            "        elif when == \"tomorrow\":\n"
            "            self.daily_loss_reset_at = (datetime.now() + timedelta(days=1)).replace(\n"
            "                hour=0, minute=0, second=0, microsecond=0)\n"
            "            log.runtime.info(f\"[Risk] Daily loss cap will clear at {self.daily_loss_reset_at.isoformat()} \"\n"
            "                             f\"(manual — this also happens automatically at midnight regardless)\")\n"
            "        else:\n"
            "            try:\n"
            "                _hours = float(when)\n"
            "            except (TypeError, ValueError):\n"
            "                _hours = 2.0\n"
            "            self.daily_loss_reset_at = datetime.now() + timedelta(hours=_hours)\n"
            "            log.runtime.info(f\"[Risk] Daily loss cap scheduled to clear in {_hours}h (manual)\")\n"
            "        self._persist_state()\n"
            "\n"
            "    def reset_consecutive_losses(self, when: str = \"now\"):\n",

            "add daily-loss reset methods",
        ),
        (
            "                \"loss_block_started_at\": self.loss_block_started_at.isoformat() if self.loss_block_started_at else None,  # added\n"
            "                \"loss_block_reset_at\":   self.loss_block_reset_at.isoformat() if self.loss_block_reset_at else None,      # added\n"
            "                \"scalp_enabled\":      bool(getattr(getattr(config, 'scalp', None), 'enabled', False)),\n",

            "                \"loss_block_started_at\": self.loss_block_started_at.isoformat() if self.loss_block_started_at else None,  # added\n"
            "                \"loss_block_reset_at\":   self.loss_block_reset_at.isoformat() if self.loss_block_reset_at else None,      # added\n"
            "                \"daily_loss_reset_at\":   self.daily_loss_reset_at.isoformat() if self.daily_loss_reset_at else None,      # added\n"
            "                \"scalp_enabled\":      bool(getattr(getattr(config, 'scalp', None), 'enabled', False)),\n",

            "persist daily_loss_reset_at",
        ),
        (
            "        try:\n"
            "            if _state.get(\"loss_block_started_at\"):\n"
            "                self.loss_block_started_at = datetime.fromisoformat(_state[\"loss_block_started_at\"])\n"
            "            if _state.get(\"loss_block_reset_at\"):\n"
            "                self.loss_block_reset_at = datetime.fromisoformat(_state[\"loss_block_reset_at\"])\n"
            "        except Exception:\n"
            "            pass\n",

            "        try:\n"
            "            if _state.get(\"loss_block_started_at\"):\n"
            "                self.loss_block_started_at = datetime.fromisoformat(_state[\"loss_block_started_at\"])\n"
            "            if _state.get(\"loss_block_reset_at\"):\n"
            "                self.loss_block_reset_at = datetime.fromisoformat(_state[\"loss_block_reset_at\"])\n"
            "            if _state.get(\"daily_loss_reset_at\"):  # added\n"
            "                self.daily_loss_reset_at = datetime.fromisoformat(_state[\"daily_loss_reset_at\"])\n"
            "        except Exception:\n"
            "            pass\n",

            "restore daily_loss_reset_at on startup",
        ),
    ]
    patch_file("risk.py", edits, marker="Added. Clears self.daily_loss if a manual reset was scheduled")


# ─────────────────────────────────────────────────────────────────────────
# 3. session.py — symbol exclusion check
# ─────────────────────────────────────────────────────────────────────────
def patch_session_py():
    edits = [
        (
            "def can_scan_symbol(symbol: str) -> bool:\n"
            "    \"\"\"Whether `symbol` should even be scanned right now (data gathering).\n"
            "    Crypto: always, unless Market Mode is forex_only. Forex/Gold: not while\n"
            "    the forex market is weekend-closed, and not if Market Mode is crypto_only.\"\"\"\n"
            "    is_crypto = _is_crypto_symbol(symbol)\n",

            "def is_symbol_excluded(symbol: str) -> bool:\n"
            "    \"\"\"Added. Manual per-symbol exclusion — checked before anything else.\"\"\"\n"
            "    excluded = getattr(_config, 'excluded_symbols', []) or []\n"
            "    return symbol in excluded\n"
            "\n"
            "\n"
            "def can_scan_symbol(symbol: str) -> bool:\n"
            "    \"\"\"Whether `symbol` should even be scanned right now (data gathering).\n"
            "    Crypto: always, unless Market Mode is forex_only. Forex/Gold: not while\n"
            "    the forex market is weekend-closed, and not if Market Mode is crypto_only.\"\"\"\n"
            "    if is_symbol_excluded(symbol):  # added — manual exclusion checked first\n"
            "        return False\n"
            "    is_crypto = _is_crypto_symbol(symbol)\n",

            "add symbol exclusion check to can_scan_symbol",
        ),
        (
            "def can_trade_now(symbol: str) -> Tuple[bool, str]:\n"
            "    \"\"\"Whether a NEW trade may be OPENED right now for `symbol`.\n"
            "    Separate from can_scan_symbol — the bot can keep scanning/logging\n"
            "    outside these hours, it just won't open new positions.\"\"\"\n"
            "    _is_crypto = _is_crypto_symbol(symbol)\n",

            "def can_trade_now(symbol: str) -> Tuple[bool, str]:\n"
            "    \"\"\"Whether a NEW trade may be OPENED right now for `symbol`.\n"
            "    Separate from can_scan_symbol — the bot can keep scanning/logging\n"
            "    outside these hours, it just won't open new positions.\"\"\"\n"
            "    if is_symbol_excluded(symbol):  # added\n"
            "        return False, \"Symbol manually excluded\"\n"
            "    _is_crypto = _is_crypto_symbol(symbol)\n",

            "add symbol exclusion check to can_trade_now",
        ),
    ]
    patch_file("session.py", edits, marker="Added. Manual per-symbol exclusion — checked before anything else")


# ─────────────────────────────────────────────────────────────────────────
# 4. trade_stats.py — per-symbol breakdown function
# ─────────────────────────────────────────────────────────────────────────
def patch_trade_stats_py():
    edits = [
        (
            "def compute(trades: List[Dict], start_balance: float) -> Dict:\n",

            "def compute_stats_by_symbol(trades):\n"
            "    \"\"\"Added. Groups closed trades by symbol and computes win rate, P&L,\n"
            "    and profit factor per symbol — so symbol-exclusion decisions can be\n"
            "    made from real data instead of memory/anecdote.\"\"\"\n"
            "    from collections import defaultdict\n"
            "    groups = defaultdict(list)\n"
            "    for t in trades:\n"
            "        sym = t.get('symbol_display', t.get('symbol', '?'))\n"
            "        groups[sym].append(t)\n"
            "\n"
            "    out = {}\n"
            "    for sym, tlist in groups.items():\n"
            "        wins   = [t for t in tlist if t.get('pnl', 0) > 0]\n"
            "        losses = [t for t in tlist if t.get('pnl', 0) < 0]\n"
            "        total_pnl  = sum(t.get('pnl', 0) for t in tlist)\n"
            "        gross_win  = sum(t.get('pnl', 0) for t in wins)\n"
            "        gross_loss = sum(abs(t.get('pnl', 0)) for t in losses)\n"
            "        out[sym] = {\n"
            "            'trades':      len(tlist),\n"
            "            'wins':        len(wins),\n"
            "            'losses':      len(losses),\n"
            "            'win_rate':    round(len(wins) / len(tlist) * 100, 1) if tlist else 0,\n"
            "            'total_pnl':   round(total_pnl, 2),\n"
            "            'profit_factor': round(gross_win / max(gross_loss, 0.01), 2),\n"
            "        }\n"
            "    return out\n"
            "\n"
            "\n"
            "def compute_stats(trades, start_balance):\n",

            "add compute_stats_by_symbol function",
        ),
    ]
    patch_file("trade_stats.py", edits, marker="Added. Groups closed trades by symbol and computes win rate")


# ─────────────────────────────────────────────────────────────────────────
# 5. telegram_notify.py — extend /reset menu, add /symbols, /exclude, /include
# ─────────────────────────────────────────────────────────────────────────
def patch_telegram_notify_py():
    edits = [
        (
            "import requests\n"
            "import logger as log\n",

            "import requests\n"
            "import logger as log\n"
            "import config  # added — needed for excluded_symbols in _handle_symbols\n",

            "import config module",
        ),
        (
            "                 reset_losses_fn: Optional[Callable] = None):  # added\n",

            "                 reset_losses_fn: Optional[Callable] = None,  # added\n"
            "                 reset_daily_loss_fn: Optional[Callable] = None,  # added\n"
            "                 exclude_symbol_fn: Optional[Callable] = None,    # added\n"
            "                 include_symbol_fn: Optional[Callable] = None,    # added\n"
            "                 get_symbol_stats_fn: Optional[Callable] = None): # added\n",

            "constructor new params",
        ),
        (
            "        self.reset_losses_fn = reset_losses_fn            # added\n",

            "        self.reset_losses_fn = reset_losses_fn            # added\n"
            "        self.reset_daily_loss_fn = reset_daily_loss_fn    # added\n"
            "        self.exclude_symbol_fn = exclude_symbol_fn        # added\n"
            "        self.include_symbol_fn = include_symbol_fn        # added\n"
            "        self.get_symbol_stats_fn = get_symbol_stats_fn    # added\n",

            "store new callbacks",
        ),
        (
            "        elif command == \"/reset\":\n"
            "            self._handle_reset()\n",

            "        elif command == \"/reset\":\n"
            "            self._handle_reset()\n"
            "\n"
            "        elif command == \"/symbols\":\n"
            "            self._handle_symbols()\n"
            "\n"
            "        elif command.startswith(\"/exclude\"):\n"
            "            self._handle_exclude(command)\n"
            "\n"
            "        elif command.startswith(\"/include\"):\n"
            "            self._handle_include(command)\n",

            "new command routing",
        ),
        (
            "    def _handle_scan(self):\n"
            "        \"\"\"Restored by fixup patch (originally patch v6). Triggers an\n"
            "        immediate rescan — same as the dashboard's Force Scan button.\"\"\"\n",

            "    def _handle_symbols(self):\n"
            "        \"\"\"Added. Per-symbol win rate / P&L / profit factor breakdown.\"\"\"\n"
            "        if not self.get_symbol_stats_fn:\n"
            "            self._reply(\"⚠️ Not available yet.\")\n"
            "            return\n"
            "        stats = self.get_symbol_stats_fn() or {}\n"
            "        if not stats:\n"
            "            self._reply(\"📊 No closed trades yet.\")\n"
            "            return\n"
            "        excluded = getattr(config, 'excluded_symbols', []) or []\n"
            "        lines = [\"📊 <b>Performance by Symbol</b>\", DIVIDER, \"\"]\n"
            "        for sym, s in sorted(stats.items(), key=lambda kv: kv[1]['total_pnl']):\n"
            "            tag = \" 🚫 excluded\" if sym.replace('/', '') in excluded or sym in excluded else \"\"\n"
            "            pnl_str = f\"{'+' if s['total_pnl'] >= 0 else ''}{s['total_pnl']:.2f}\"\n"
            "            lines.append(f\"<b>{sym}</b>{tag}\")\n"
            "            lines.append(\n"
            "                f\"<pre>{'Trades':<10}{s['trades']:>8}\\n\"\n"
            "                f\"{'Win Rate':<10}{s['win_rate']:>7.1f}%\\n\"\n"
            "                f\"{'P&L':<10}{pnl_str:>8}\\n\"\n"
            "                f\"{'PF':<10}{s['profit_factor']:>8.2f}</pre>\"\n"
            "            )\n"
            "        lines.append(f\"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\")\n"
            "        self._reply(\"\\n\".join(lines))\n"
            "\n"
            "    def _handle_exclude(self, command: str):\n"
            "        \"\"\"Added. /exclude XAUUSD — stops scanning/trading that symbol.\"\"\"\n"
            "        parts = command.split()\n"
            "        if len(parts) < 2:\n"
            "            self._reply(\"Usage: /exclude SYMBOL (e.g. /exclude XAUUSD)\")\n"
            "            return\n"
            "        sym = parts[1].upper().replace('/', '')\n"
            "        if self.exclude_symbol_fn:\n"
            "            self.exclude_symbol_fn(sym)\n"
            "            self._reply(f\"🚫 <b>{sym}</b> excluded — will not be scanned or traded.\")\n"
            "        else:\n"
            "            self._reply(\"⚠️ Not connected.\")\n"
            "\n"
            "    def _handle_include(self, command: str):\n"
            "        \"\"\"Added. /include XAUUSD — resumes scanning/trading that symbol.\"\"\"\n"
            "        parts = command.split()\n"
            "        if len(parts) < 2:\n"
            "            self._reply(\"Usage: /include SYMBOL (e.g. /include XAUUSD)\")\n"
            "            return\n"
            "        sym = parts[1].upper().replace('/', '')\n"
            "        if self.include_symbol_fn:\n"
            "            self.include_symbol_fn(sym)\n"
            "            self._reply(f\"✅ <b>{sym}</b> re-included — scanning/trading resumed.\")\n"
            "        else:\n"
            "            self._reply(\"⚠️ Not connected.\")\n"
            "\n"
            "    def _handle_scan(self):\n"
            "        \"\"\"Restored by fixup patch (originally patch v6). Triggers an\n"
            "        immediate rescan — same as the dashboard's Force Scan button.\"\"\"\n",

            "add _handle_symbols/_handle_exclude/_handle_include",
        ),
        (
            "        kb = {\n"
            "            \"inline_keyboard\": [\n"
            "                [{\"text\": \"🔄 Reset Now\", \"callback_data\": \"reset:now\"}],\n"
            "                [{\"text\": \"⏰ Reset in 2 hours\", \"callback_data\": \"reset:2\"}],\n"
            "                [{\"text\": \"⏰ Reset in 6 hours\", \"callback_data\": \"reset:6\"}],\n"
            "                [{\"text\": \"📅 Reset Tomorrow (UTC midnight)\", \"callback_data\": \"reset:tomorrow\"}],\n"
            "            ]\n"
            "        }\n"
            "        self._send_keyboard(\n"
            "            \"🔁 <b>Reset Consecutive-Loss Block</b>\\n\"\n"
            "            f\"{DIVIDER}\\n\\n\"\n"
            "            \"If the bot has stopped opening new trades after hitting the\\n\"\n"
            "            \"consecutive-loss limit, choose when to clear it:\",\n"
            "            kb,\n"
            "        )\n",

            "        kb = {\n"
            "            \"inline_keyboard\": [\n"
            "                [{\"text\": \"🔄 Reset Consecutive-Loss Now\", \"callback_data\": \"reset:now\"}],\n"
            "                [{\"text\": \"⏰ Consecutive-Loss in 2h\", \"callback_data\": \"reset:2\"}],\n"
            "                [{\"text\": \"⏰ Consecutive-Loss in 6h\", \"callback_data\": \"reset:6\"}],\n"
            "                [{\"text\": \"📅 Consecutive-Loss Tomorrow\", \"callback_data\": \"reset:tomorrow\"}],\n"
            "                [{\"text\": \"🔄 Reset Daily Loss Cap Now\", \"callback_data\": \"dreset:now\"}],  # added\n"
            "                [{\"text\": \"⏰ Daily Loss Cap in 2h\", \"callback_data\": \"dreset:2\"}],  # added\n"
            "            ]\n"
            "        }\n"
            "        self._send_keyboard(\n"
            "            \"🔁 <b>Reset Trading Blocks</b>\\n\"\n"
            "            f\"{DIVIDER}\\n\\n\"\n"
            "            \"These are TWO separate blocks — check which one is actually\\n\"\n"
            "            \"active with /status or /today before choosing:\\n\\n\"\n"
            "            \"<b>Consecutive-loss</b> — trips after repeated losing trades\\n\"\n"
            "            \"<b>Daily loss cap</b> — trips once today's realized loss hits\\n\"\n"
            "            \"the daily limit, independent of streaks\",\n"
            "            kb,\n"
            "        )\n",

            "extend reset menu with daily-loss-cap options",
        ),
        (
            "        elif data.startswith(\"reset:\") and self.reset_losses_fn:  # added\n"
            "            _when = data.split(\":\", 1)[1]\n"
            "            self.reset_losses_fn(_when)\n"
            "            _label = {\"now\": \"immediately\", \"tomorrow\": \"at tomorrow's UTC midnight\"}.get(_when, f\"in {_when}h\")\n"
            "            if cb_id:\n"
            "                self._answer_callback(cb_id)\n"
            "            if message_id:\n"
            "                self._edit_message(message_id, f\"✅ <b>Consecutive-loss block will clear {_label}.</b>\", None)\n"
            "            return\n",

            "        elif data.startswith(\"reset:\") and self.reset_losses_fn:  # added\n"
            "            _when = data.split(\":\", 1)[1]\n"
            "            self.reset_losses_fn(_when)\n"
            "            _label = {\"now\": \"immediately\", \"tomorrow\": \"at tomorrow's UTC midnight\"}.get(_when, f\"in {_when}h\")\n"
            "            if cb_id:\n"
            "                self._answer_callback(cb_id)\n"
            "            if message_id:\n"
            "                self._edit_message(message_id, f\"✅ <b>Consecutive-loss block will clear {_label}.</b>\", None)\n"
            "            return\n"
            "        elif data.startswith(\"dreset:\") and self.reset_daily_loss_fn:  # added\n"
            "            _when = data.split(\":\", 1)[1]\n"
            "            self.reset_daily_loss_fn(_when)\n"
            "            _label = {\"now\": \"immediately\"}.get(_when, f\"in {_when}h\")\n"
            "            if cb_id:\n"
            "                self._answer_callback(cb_id)\n"
            "            if message_id:\n"
            "                self._edit_message(message_id, f\"✅ <b>Daily loss cap will clear {_label}.</b>\", None)\n"
            "            return\n",

            "callback dispatch for daily-loss reset options",
        ),
        (
            "                \"/reset - Clear the consecutive-loss trading block\\n\"\n",

            "                \"/reset - Clear the consecutive-loss OR daily-loss block\\n\"\n"
            "                \"/symbols - Win rate / P&L breakdown by symbol\\n\"\n"
            "                \"/exclude SYMBOL - Stop trading a symbol (e.g. /exclude XAUUSD)\\n\"\n"
            "                \"/include SYMBOL - Resume trading a symbol\\n\"\n",

            "/help text mentions new commands",
        ),
    ]
    patch_file("telegram_notify.py", edits, marker="constructor new params".replace("constructor new params", "reset_daily_loss_fn: Optional[Callable] = None,  # added"))


# ─────────────────────────────────────────────────────────────────────────
# 6. bot.py — wire everything through
# ─────────────────────────────────────────────────────────────────────────
def patch_bot_py():
    edits = [
        (
            "        reset_losses_fn=lambda when: risk_eng.reset_consecutive_losses(when),  # added\n"
            "    )\n",

            "        reset_losses_fn=lambda when: risk_eng.reset_consecutive_losses(when),  # added\n"
            "        reset_daily_loss_fn=lambda when: risk_eng.reset_daily_loss(when),  # added\n"
            "        exclude_symbol_fn=lambda sym: (\n"
            "            config.excluded_symbols.append(sym) if sym not in config.excluded_symbols else None\n"
            "        ),  # added\n"
            "        include_symbol_fn=lambda sym: (\n"
            "            config.excluded_symbols.remove(sym) if sym in config.excluded_symbols else None\n"
            "        ),  # added\n"
            "        get_symbol_stats_fn=lambda: compute_stats_by_symbol(storage.get_trades()),  # added\n"
            "    )\n",

            "wire new callbacks into start_command_listener",
        ),
        (
            "from trade_stats      import compute as compute_stats, equity_curve\n",

            "from trade_stats      import compute as compute_stats, equity_curve, compute_stats_by_symbol  # added compute_stats_by_symbol\n",

            "import compute_stats_by_symbol",
        ),
    ]
    patch_file("bot.py", edits, marker="reset_daily_loss_fn=lambda when: risk_eng.reset_daily_loss(when)")


def main():
    print(f"GeeTools Trader daily-reset + exclusion patch — running in: {ROOT}\n")

    patch_config_yaml()
    patch_config_py()
    patch_risk_py()
    patch_session_py()
    patch_trade_stats_py()
    patch_telegram_notify_py()
    patch_bot_py()

    print("Applied:")
    for f in APPLIED:
        print(f"  ✅ {f}")
    if SKIPPED:
        print("\nSkipped (already patched):")
        for s in SKIPPED:
            print(f"  ⏭  {s}")
    if FAILURES:
        print("\n⚠️  Issues (review manually):")
        for f in FAILURES:
            print(f"  ❌ {f}")
        print(f"\nOriginals were backed up as <file>.bak_{STAMP} before any edits.")
        sys.exit(1)

    print(f"\nAll done. Originals backed up as <file>.bak_{STAMP}.")
    print("New commands: /reset (now covers daily-loss cap too), /symbols,")
    print("/exclude SYMBOL, /include SYMBOL.")


if __name__ == "__main__":
    main()
