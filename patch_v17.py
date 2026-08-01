#!/usr/bin/env python3
"""
GeeTools Trader — Patch v17: Fix the broken periodic Telegram heartbeat
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder, after patches v1-v16:

    python apply_patch_v17.py

Confirmed from your screenshots: the periodic "ACTIVE TRADE LOG & STATUS"
heartbeat (every 15 min) showed Cur == Entry exactly, P&L always $0.00,
and "Open: ?m" — while /status on the SAME trade at nearly the same time
correctly showed uPnL -$11.66. Root cause, found in the code: the
heartbeat's data-gathering callbacks are lambdas that call locals() to try
to reach the main loop's `price`/`risk_eng` variables — but locals()
inside a lambda only ever sees the lambda's own (empty) local namespace,
never the enclosing function's variables. That's not how it looks up
closures at all, so those calls silently always hit their fallback value:

  - current_price always fell back to entry           -> Cur always == Entry
  - which made unrealized_pnl always compute to exactly $0.00
  - get_balance_fn always fell back to raw config START_BALANCE, never the
    real live risk_eng.balance (invisible right now since both happen to
    be $10,000 with zero closed trades — but wrong the moment a trade
    closes and real P&L accumulates)
  - duration_mins was never populated anywhere, so it always showed the
    literal string '?' -> "Open: ?m"

What this does:

  1. Replaces the broken lambdas with a small function that reuses the
     SAME live-price-fetching logic /status already uses correctly
     (_get_trade_context), so current_price/unrealized_pnl are always
     real, live numbers.
  2. Computes real duration_mins from the trade's stored open_time.
  3. Fixes get_balance_fn to a plain closure (no locals() misuse) so it
     always reflects the true current balance.
  4. Adds a Risked/Available line to the heartbeat message, matching what
     /status already shows, so the two are closer in usefulness.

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


def patch_bot_py():
    edits = [
        (
            "    tg.start_periodic_heartbeat(\n"
            "        get_active_trades_fn=lambda: ([{\n"
            "            **open_trade,\n"
            "            \"current_price\": locals().get(\"price\", open_trade.get(\"entry\", 0.0)),\n"
            "            \"unrealized_pnl\": round(\n"
            "                ((locals().get(\"price\", open_trade[\"entry\"]) - open_trade[\"entry\"])\n"
            "                 if open_trade.get(\"direction\") == \"BUY\" \n"
            "                 else (open_trade[\"entry\"] - locals().get(\"price\", open_trade[\"entry\"])))\n"
            "                * open_trade.get(\"qty\", 0.0), 2\n"
            "            )\n"
            "        }] if open_trade else []),\n"
            "        get_balance_fn=lambda: risk_eng.balance if 'risk_eng' in locals() else START_BALANCE,\n"
            "        interval_minutes=15,\n"
            "        only_if_active=True\n"
            "    )\n",

            "    def _get_active_trades_for_heartbeat():\n"
            "        \"\"\"Fixed by patch v17. The previous version used locals() inside a\n"
            "        lambda, which can never actually reach the main loop's `price`\n"
            "        variable through a closure — current_price silently always fell\n"
            "        back to entry, making unrealized P&L permanently show $0.00 and\n"
            "        duration always show '?m'. This reuses the same live-price fetch\n"
            "        /status already uses correctly.\"\"\"\n"
            "        t, _ = _get_trade_context()\n"
            "        if not t:\n"
            "            return []\n"
            "        try:\n"
            "            open_dt = datetime.fromisoformat(t.get(\"open_time\", \"\"))\n"
            "            t[\"duration_mins\"] = int((datetime.now() - open_dt).total_seconds() / 60)\n"
            "        except Exception:\n"
            "            t[\"duration_mins\"] = \"?\"\n"
            "        t[\"risk_usd\"] = open_trade.get(\"risk_usd\", 0.0) if open_trade else 0.0\n"
            "        return [t]\n"
            "\n"
            "    tg.start_periodic_heartbeat(\n"
            "        get_active_trades_fn=_get_active_trades_for_heartbeat,\n"
            "        get_balance_fn=lambda: risk_eng.balance,  # fixed by patch v17 — was locals()-gated, always False\n"
            "        interval_minutes=15,\n"
            "        only_if_active=True\n"
            "    )\n",

            "fix heartbeat data-gathering callbacks",
        ),
    ]
    patch_file("bot.py", edits, marker="which can never actually reach the main loop's")


def patch_telegram_notify_py():
    edits = [
        (
            "        trade_pnl_str = f\"{'+' if pnl >= 0 else ''}${pnl:.2f}\"\n"
            "\n"
            "        msg += (\n"
            "            f\"<b>#{i} {symbol} ({d})</b>\\n\"\n"
            "            f\"Entry: <code>{entry:,.4f}</code> | Cur: <code>{current:,.4f}</code>\\n\"\n"
            "            f\"SL: <code>{sl:,.4f}</code> | TP: <code>{tp:,.4f}</code>\\n\"\n"
            "            f\"P&L: <b>{trade_pnl_str}</b> | Open: {duration}m\\n\\n\"\n"
            "        )\n",

            "        trade_pnl_str = f\"{'+' if pnl >= 0 else ''}${pnl:.2f}\"\n"
            "        risk_usd  = trade.get('risk_usd', 0.0)  # added by patch v17\n"
            "        available = balance - risk_usd\n"
            "\n"
            "        msg += (\n"
            "            f\"<b>#{i} {symbol} ({d})</b>\\n\"\n"
            "            f\"Entry: <code>{entry:,.4f}</code> | Cur: <code>{current:,.4f}</code>\\n\"\n"
            "            f\"SL: <code>{sl:,.4f}</code> | TP: <code>{tp:,.4f}</code>\\n\"\n"
            "            f\"P&L: <b>{trade_pnl_str}</b> | Open: {duration}m\\n\"\n"
            "            f\"Risked: ${risk_usd:,.2f} | Available: ${available:,.2f}\\n\\n\"\n"
            "        )\n",

            "add Risked/Available line to heartbeat",
        ),
    ]
    patch_file("telegram_notify.py", edits, marker="risk_usd  = trade.get('risk_usd', 0.0)  # added by patch v17")


def main():
    print(f"GeeTools Trader patch v17 — running in: {ROOT}\n")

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
    print("Next heartbeat (up to 15 min) should show a real current price,")
    print("real P&L, real duration in minutes, and Risked/Available — not")
    print("a frozen Entry price and $0.00.")


if __name__ == "__main__":
    main()
