#!/usr/bin/env python3
"""
GeeTools Trader — Patch v6: /status shows live scanning info, not just trades
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder, after patches v1-v5:

    python apply_patch_v6.py

The bug: when there's no open trade, bot.py's dashboard-save step pulled
the signal/confidence/breakdown for /status from a local variable (`sig`)
that was only ever assigned AFTER a trade successfully opened. If the gate
blocked every candidate that scan (like BTC getting blocked by MTF 11
scans in a row in your log), `sig` stayed empty or stale from whatever the
last open trade was — so /status showed little or nothing useful while
the bot was actively scanning and rejecting setups.

What this does:

  1. bot.py — computes the candidate's full signal (`sig`, with breakdown/
     buy-score/sell-score) right alongside the indicators, BEFORE the gate
     call, for every candidate tried — not just ones that get approved.
     So /status now always reflects whatever the bot most recently
     evaluated, blocked or not.
  2. bot.py — tracks the gate's decision summary (e.g. "BLOCKED by MTF: 1H
     BEARISH directly opposes BUY") into the dashboard, so /status can show
     WHY nothing is trading, not just that nothing is trading.
  3. telegram_notify.py — /status now prints that gate line, right under
     the signal/breakdown, whenever there's no open position.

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
# 1. bot.py
# ─────────────────────────────────────────────────────────────────────────
def patch_bot_py():
    edits = [
        (
            "    last_mtf   = None\n"
            "    last_cal   = None\n"
            "    last_lvl   = None\n"
            "    last_pat   = None\n",

            "    last_mtf   = None\n"
            "    last_cal   = None\n"
            "    last_lvl   = None\n"
            "    last_pat   = None\n"
            "    last_gate_summary = None  # added by patch v6 — shown in /status even mid-scan\n",

            "last_* tracker init (add last_gate_summary)",
        ),
        (
            "                            # Computed here (added by patch v5) so ADX/MACD hard vetoes\n"
            "                            # in the gate can see entry-timeframe indicators — previously\n"
            "                            # this was only computed AFTER the gate had already approved.\n"
            "                            ind = compute_all(candles)\n"
            "\n"
            "                            gate = run_gate(\n"
            "                                symbol=sym_name, direction=direction,\n"
            "                                confidence=best.confidence,\n"
            "                                cal_status=cal_status, mtf_result=mtf,\n"
            "                                level_ctx=level_ctx, pat_ctx=pat_ctx,\n"
            "                                open_trades=open_list, ind=ind,\n"
            "                            )\n"
            "\n"
            "                            # Show gate result in terminal\n",

            "                            # Computed here (added by patch v5) so ADX/MACD hard vetoes\n"
            "                            # in the gate can see entry-timeframe indicators — previously\n"
            "                            # this was only computed AFTER the gate had already approved.\n"
            "                            ind = compute_all(candles)\n"
            "                            # Computed unconditionally too (added by patch v6) — so /status\n"
            "                            # reflects whatever candidate is actually being evaluated right\n"
            "                            # now, even when the gate ends up blocking it.\n"
            "                            sig = compute_signal(ind, detect_regime(ind), symbol=sym_name, candles=candles)\n"
            "\n"
            "                            gate = run_gate(\n"
            "                                symbol=sym_name, direction=direction,\n"
            "                                confidence=best.confidence,\n"
            "                                cal_status=cal_status, mtf_result=mtf,\n"
            "                                level_ctx=level_ctx, pat_ctx=pat_ctx,\n"
            "                                open_trades=open_list, ind=ind,\n"
            "                            )\n"
            "                            last_gate_summary = gate.summary  # added by patch v6\n"
            "\n"
            "                            # Show gate result in terminal\n",

            "compute sig unconditionally + track gate summary",
        ),
        (
            "                            if gate.approved:\n"
            "                                # ── ALL FILTERS PASSED — OPEN TRADE ──────────────\n"
            "                                # `ind` already computed above (added by patch v5),\n"
            "                                # reused here instead of recomputing from the same candles.\n"
            "                                _sig_v4 = compute_signal(\n"
            "                                    ind, detect_regime(ind),\n"
            "                                    symbol=sym_name, candles=candles\n"
            "                                )\n",

            "                            if gate.approved:\n"
            "                                # ── ALL FILTERS PASSED — OPEN TRADE ──────────────\n"
            "                                # `ind` (patch v5) and `sig` (patch v6) already computed\n"
            "                                # above, reused here instead of recomputing.\n"
            "                                _sig_v4 = sig\n",

            "reuse sig instead of recomputing after approval",
        ),
        (
            "                \"pattern\": {\n"
            "                    \"bias\":    last_pat.net_bias              if last_pat else None,\n"
            "                    \"name\":    last_pat.strongest_pattern.name if last_pat and last_pat.strongest_pattern else None,\n"
            "                },\n",

            "                \"pattern\": {\n"
            "                    \"bias\":    last_pat.net_bias              if last_pat else None,\n"
            "                    \"name\":    last_pat.strongest_pattern.name if last_pat and last_pat.strongest_pattern else None,\n"
            "                },\n"
            "                \"gate_summary\": last_gate_summary,  # added by patch v6\n",

            "dashboard dict gate_summary",
        ),
        (
            "    tg.start_command_listener(\n"
            "        get_trade_context_fn=_get_trade_context,\n"
            "        close_trade_fn=execute_manual_close,\n"
            "        get_dashboard_fn=storage.get_dashboard,\n"
            "        pause_fn=lambda: risk_eng.set_paused(True),                       # added by patch v3\n"
            "        resume_fn=lambda: risk_eng.set_paused(False),                     # added by patch v3\n"
            "        get_settings_fn=lambda: risk_eng.get_settings(),                  # added by patch v3\n"
            "        toggle_scalp_fn=lambda: risk_eng.set_scalp_enabled(\n"
            "            not bool(getattr(getattr(config, 'scalp', None), 'enabled', False))),\n"
            "        toggle_schedule_fn=lambda: risk_eng.set_schedule_mode(\n"
            "            '24_7' if getattr(getattr(config, 'schedule', None), 'trading_mode', 'day_only') == 'day_only' else 'day_only'),\n"
            "        toggle_pause_fn=lambda: risk_eng.set_paused(not risk_eng.paused),\n"
            "    )\n",

            "    def force_scan():\n"
            "        \"\"\"Added by patch v6. Triggers an immediate rescan next tick —\n"
            "        same effect as the dashboard's Force Scan button, exposed to Telegram.\"\"\"\n"
            "        nonlocal iteration\n"
            "        iteration = 1\n"
            "        _console.print(\"  [cyan]⚡ Force scan triggered from Telegram[/]\")\n"
            "\n"
            "    tg.start_command_listener(\n"
            "        get_trade_context_fn=_get_trade_context,\n"
            "        close_trade_fn=execute_manual_close,\n"
            "        get_dashboard_fn=storage.get_dashboard,\n"
            "        pause_fn=lambda: risk_eng.set_paused(True),                       # added by patch v3\n"
            "        resume_fn=lambda: risk_eng.set_paused(False),                     # added by patch v3\n"
            "        get_settings_fn=lambda: risk_eng.get_settings(),                  # added by patch v3\n"
            "        toggle_scalp_fn=lambda: risk_eng.set_scalp_enabled(\n"
            "            not bool(getattr(getattr(config, 'scalp', None), 'enabled', False))),\n"
            "        toggle_schedule_fn=lambda: risk_eng.set_schedule_mode(\n"
            "            '24_7' if getattr(getattr(config, 'schedule', None), 'trading_mode', 'day_only') == 'day_only' else 'day_only'),\n"
            "        toggle_pause_fn=lambda: risk_eng.set_paused(not risk_eng.paused),\n"
            "        force_scan_fn=force_scan,                                         # added by patch v6\n"
            "    )\n",

            "force_scan function + wiring",
        ),
    ]
    patch_file("bot.py", edits, marker="reflects whatever candidate is actually being evaluated right")


# ─────────────────────────────────────────────────────────────────────────
# 2. telegram_notify.py — show the gate/block reason in /status
# ─────────────────────────────────────────────────────────────────────────
def patch_telegram_notify_py():
    edits = [
        (
            "        bd = (d.get(\"breakdown\") or {}).get(\"BUY\" if conf and d.get('buy_score', 0) >= d.get('sell_score', 0) else \"SELL\", {})\n"
            "        if bd:\n"
            "            parts = [f\"{k[:4].capitalize()} {v:.0f}%\" for k, v in bd.items()]\n"
            "            lines.append(\"Breakdown: \" + \"  \".join(parts))\n",

            "        bd = (d.get(\"breakdown\") or {}).get(\"BUY\" if conf and d.get('buy_score', 0) >= d.get('sell_score', 0) else \"SELL\", {})\n"
            "        if bd:\n"
            "            parts = [f\"{k[:4].capitalize()} {v:.0f}%\" for k, v in bd.items()]\n"
            "            lines.append(\"Breakdown: \" + \"  \".join(parts))\n"
            "\n"
            "        gate_summary = d.get(\"gate_summary\")  # added by patch v6\n"
            "        if gate_summary and not d.get(\"open_trade\"):\n"
            "            lines.append(f\"Gate: {esc(gate_summary)}\")\n",

            "gate summary line in _build_rich_status",
        ),
        (
            "    def __init__(self, token: str, allowed_chat_id: str, get_trade_context_fn: Optional[Callable] = None,\n"
            "                 close_trade_fn: Optional[Callable] = None, get_dashboard_fn: Optional[Callable] = None,\n"
            "                 pause_fn: Optional[Callable] = None, resume_fn: Optional[Callable] = None,\n"
            "                 get_settings_fn: Optional[Callable] = None, toggle_scalp_fn: Optional[Callable] = None,\n"
            "                 toggle_schedule_fn: Optional[Callable] = None, toggle_pause_fn: Optional[Callable] = None):\n"
            "        self.token = token\n"
            "        self.chat_id = str(allowed_chat_id)\n"
            "        self.get_trade_context_fn = get_trade_context_fn\n"
            "        self.close_trade_fn = close_trade_fn\n"
            "        self.get_dashboard_fn = get_dashboard_fn  # added by patch\n"
            "        self.pause_fn = pause_fn                          # added by patch v3\n"
            "        self.resume_fn = resume_fn                        # added by patch v3\n"
            "        self.get_settings_fn = get_settings_fn            # added by patch v3\n"
            "        self.toggle_scalp_fn = toggle_scalp_fn            # added by patch v3\n"
            "        self.toggle_schedule_fn = toggle_schedule_fn      # added by patch v3\n"
            "        self.toggle_pause_fn = toggle_pause_fn            # added by patch v3\n"
            "        self.offset = 0\n"
            "        self.is_running = False\n",

            "    def __init__(self, token: str, allowed_chat_id: str, get_trade_context_fn: Optional[Callable] = None,\n"
            "                 close_trade_fn: Optional[Callable] = None, get_dashboard_fn: Optional[Callable] = None,\n"
            "                 pause_fn: Optional[Callable] = None, resume_fn: Optional[Callable] = None,\n"
            "                 get_settings_fn: Optional[Callable] = None, toggle_scalp_fn: Optional[Callable] = None,\n"
            "                 toggle_schedule_fn: Optional[Callable] = None, toggle_pause_fn: Optional[Callable] = None,\n"
            "                 force_scan_fn: Optional[Callable] = None):\n"
            "        self.token = token\n"
            "        self.chat_id = str(allowed_chat_id)\n"
            "        self.get_trade_context_fn = get_trade_context_fn\n"
            "        self.close_trade_fn = close_trade_fn\n"
            "        self.get_dashboard_fn = get_dashboard_fn  # added by patch\n"
            "        self.pause_fn = pause_fn                          # added by patch v3\n"
            "        self.resume_fn = resume_fn                        # added by patch v3\n"
            "        self.get_settings_fn = get_settings_fn            # added by patch v3\n"
            "        self.toggle_scalp_fn = toggle_scalp_fn            # added by patch v3\n"
            "        self.toggle_schedule_fn = toggle_schedule_fn      # added by patch v3\n"
            "        self.toggle_pause_fn = toggle_pause_fn            # added by patch v3\n"
            "        self.force_scan_fn = force_scan_fn                # added by patch v6\n"
            "        self.offset = 0\n"
            "        self.is_running = False\n",

            "constructor force_scan_fn param",
        ),
        (
            "        elif command == \"/settings\":\n"
            "            self._handle_settings()\n",

            "        elif command == \"/settings\":\n"
            "            self._handle_settings()\n"
            "\n"
            "        elif command == \"/scan\":\n"
            "            self._handle_scan()\n",

            "/scan command routing",
        ),
        (
            "    def _handle_settings(self):\n"
            "        self._send_keyboard(self._settings_text(), self._settings_keyboard())\n",

            "    def _handle_settings(self):\n"
            "        self._send_keyboard(self._settings_text(), self._settings_keyboard())\n"
            "\n"
            "    def _handle_scan(self):\n"
            "        \"\"\"Added by patch v6. Triggers an immediate rescan — same as the\n"
            "        dashboard's Force Scan button.\"\"\"\n"
            "        if self.force_scan_fn:\n"
            "            self.force_scan_fn()\n"
            "            self._reply(\"⚡ <b>Force scan triggered.</b> Next tick will rescan all symbols.\")\n"
            "        else:\n"
            "            self._reply(\"⚠️ Force scan not connected.\")\n",

            "_handle_scan method",
        ),
        (
            "                \"/settings - Tap-to-toggle menu (scalp mode / schedule / pause)\\n\"\n",

            "                \"/settings - Tap-to-toggle menu (scalp mode / schedule / pause)\\n\"\n"
            "                \"/scan - Force an immediate rescan of all symbols\\n\"\n",

            "/help text /scan addition",
        ),
        (
            "def start_command_listener(get_trade_context_fn: Optional[Callable] = None, close_trade_fn: Optional[Callable] = None,\n"
            "                            get_dashboard_fn: Optional[Callable] = None, pause_fn: Optional[Callable] = None,\n"
            "                            resume_fn: Optional[Callable] = None, get_settings_fn: Optional[Callable] = None,\n"
            "                            toggle_scalp_fn: Optional[Callable] = None, toggle_schedule_fn: Optional[Callable] = None,\n"
            "                            toggle_pause_fn: Optional[Callable] = None):\n"
            "    \"\"\"Initializes and starts the Telegram Command Listener.\"\"\"\n"
            "    global _cmd_handler\n"
            "    token, chat_id, enabled = _get_config()\n"
            "    if not enabled:\n"
            "        return\n"
            "    if _cmd_handler is None:\n"
            "        _cmd_handler = TelegramCommandHandler(\n"
            "            token, chat_id, get_trade_context_fn, close_trade_fn, get_dashboard_fn,\n"
            "            pause_fn=pause_fn, resume_fn=resume_fn, get_settings_fn=get_settings_fn,\n"
            "            toggle_scalp_fn=toggle_scalp_fn, toggle_schedule_fn=toggle_schedule_fn,\n"
            "            toggle_pause_fn=toggle_pause_fn,\n"
            "        )\n"
            "        _cmd_handler.start()\n",

            "def start_command_listener(get_trade_context_fn: Optional[Callable] = None, close_trade_fn: Optional[Callable] = None,\n"
            "                            get_dashboard_fn: Optional[Callable] = None, pause_fn: Optional[Callable] = None,\n"
            "                            resume_fn: Optional[Callable] = None, get_settings_fn: Optional[Callable] = None,\n"
            "                            toggle_scalp_fn: Optional[Callable] = None, toggle_schedule_fn: Optional[Callable] = None,\n"
            "                            toggle_pause_fn: Optional[Callable] = None, force_scan_fn: Optional[Callable] = None):\n"
            "    \"\"\"Initializes and starts the Telegram Command Listener.\"\"\"\n"
            "    global _cmd_handler\n"
            "    token, chat_id, enabled = _get_config()\n"
            "    if not enabled:\n"
            "        return\n"
            "    if _cmd_handler is None:\n"
            "        _cmd_handler = TelegramCommandHandler(\n"
            "            token, chat_id, get_trade_context_fn, close_trade_fn, get_dashboard_fn,\n"
            "            pause_fn=pause_fn, resume_fn=resume_fn, get_settings_fn=get_settings_fn,\n"
            "            toggle_scalp_fn=toggle_scalp_fn, toggle_schedule_fn=toggle_schedule_fn,\n"
            "            toggle_pause_fn=toggle_pause_fn, force_scan_fn=force_scan_fn,\n"
            "        )\n"
            "        _cmd_handler.start()\n",

            "start_command_listener force_scan_fn param",
        ),
    ]
    patch_file("telegram_notify.py", edits, marker="added by patch v6\n        if gate_summary")


def main():
    print(f"GeeTools Trader patch v6 — running in: {ROOT}\n")

    patch_bot_py()
    patch_telegram_notify_py()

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
    print("Send /status while the bot is scanning (no open trade) — you should now")
    print("see the live signal/confidence/indicators for whatever it's evaluating,")
    print("plus a 'Gate:' line showing why it hasn't traded yet.")


if __name__ == "__main__":
    main()