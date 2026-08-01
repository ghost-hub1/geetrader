#!/usr/bin/env python3
"""
GeeTools Trader — Patch v18: Breakeven buffer + fix WIN/LOSS/BREAKEVEN labeling
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder, after patches v1-v17:

    python apply_patch_v18.py

Traced your repeated BNB/USDT 08:45/08:50/08:52/08:53 trades to the exact
mechanism, confirmed in the code — this is real bot behavior, not a
display bug:

  1. update_trail() sets the stop-loss to EXACTLY the entry price once
     breakeven activates (`new_sl = max(sl, entry)` for BUY / `min(sl,
     entry)` for SELL) — no buffer at all.
  2. Scalp mode's breakeven threshold (breakeven_at_r: 0.35) combined with
     the tightened scalp stop distance means only a small favorable wiggle
     is needed to arm breakeven — very easy to trigger in the first
     minute or two of a trade, especially in the Ranging/chop conditions
     your screenshots showed.
  3. Once armed, ANY small pullback straight back to entry closes the
     trade at exactly entry price -> pnl = (entry - entry) * qty = exactly
     $0.00, every time, mathematically.
  4. The bot then rescans, the same symbol still qualifies (nothing about
     the underlying signal changed), and re-enters — repeating the cycle.

What triggers ANY automatic close, for reference: TP hit, SL hit
(including the breakeven-adjusted SL — this is what happened here), the
max_trade_hours TIME exit, a high-confidence (>=75%) opposing-signal
REVERSAL exit, or the Friday/weekend forex close guard. Manual closes
(Telegram /close, dashboard button) are separate and unaffected by any of
this.

What this patch does:

  1. Adds a small buffer when breakeven arms, so the stop locks in a tiny
     real profit instead of landing exactly on entry — a whipsaw back to
     entry no longer produces an exact wash, and in live trading this also
     covers spread/slippage instead of guaranteeing a scratch trade.
     Configurable via config.yaml -> scalp: breakeven_buffer_mult
     (default 0.10 = 10% of the stop distance locked in).
  2. Fixes the WIN/LOSS labeling (console, log, and Telegram close
     notification) to show BREAKEVEN specifically when P&L is exactly
     $0.00, instead of mislabeling a scratch trade as a LOSS.

This does NOT change how often breakeven arms (breakeven_at_r) — only
what happens once it does. If these whipsaw-and-reopen cycles keep
happening often even with the buffer, the next lever to consider is
raising breakeven_at_r itself (currently 0.35) so breakeven arms later,
which is a separate tuning decision I'd rather you choose deliberately
than have bundled into a bug fix.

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
# 1. config.yaml — breakeven buffer setting
# ─────────────────────────────────────────────────────────────────────────
def patch_config_yaml():
    edits = [
        (
            "  breakeven_at_r: 0.35        # was 0.5R — lock in breakeven sooner\n",

            "  breakeven_at_r: 0.35        # was 0.5R — lock in breakeven sooner\n"
            "  breakeven_buffer_mult: 0.10 # added by patch v18 — locks in this fraction of\n"
            "                              # the stop distance as real profit when breakeven\n"
            "                              # arms, instead of landing exactly on entry\n",

            "breakeven_buffer_mult config",
        ),
    ]
    patch_file("config.yaml", edits, marker="added by patch v18 — locks in this fraction of")


# ─────────────────────────────────────────────────────────────────────────
# 2. risk.py — breakeven buffer in update_trail
# ─────────────────────────────────────────────────────────────────────────
def patch_risk_py():
    edits = [
        (
            "            # Set breakeven once we're at the configured R profit\n"
            "            if not trade[\"breakeven_set\"] and profit_dist >= trade[\"sl_dist\"] * _scalp('breakeven_at_r', 0.5):\n"
            "                new_sl = max(sl, entry)  # SL never goes below entry\n",

            "            # Set breakeven once we're at the configured R profit\n"
            "            if not trade[\"breakeven_set\"] and profit_dist >= trade[\"sl_dist\"] * _scalp('breakeven_at_r', 0.5):\n"
            "                _be_buffer = trade[\"sl_dist\"] * _scalp('breakeven_buffer_mult', 0.10)  # added by patch v18\n"
            "                new_sl = max(sl, entry + _be_buffer)  # locks a small real profit, not an exact wash\n",

            "BUY breakeven buffer",
        ),
        (
            "            if not trade[\"breakeven_set\"] and profit_dist >= trade[\"sl_dist\"] * _scalp('breakeven_at_r', 0.5):\n"
            "                new_sl = min(sl, entry)\n",

            "            if not trade[\"breakeven_set\"] and profit_dist >= trade[\"sl_dist\"] * _scalp('breakeven_at_r', 0.5):\n"
            "                _be_buffer = trade[\"sl_dist\"] * _scalp('breakeven_buffer_mult', 0.10)  # added by patch v18\n"
            "                new_sl = min(sl, entry - _be_buffer)  # locks a small real profit, not an exact wash\n",

            "SELL breakeven buffer",
        ),
    ]
    patch_file("risk.py", edits, marker="_be_buffer = trade[\"sl_dist\"] * _scalp('breakeven_buffer_mult', 0.10)")


# ─────────────────────────────────────────────────────────────────────────
# 3. bot.py — label exact-$0.00 exits as BREAKEVEN, not LOSS
# ─────────────────────────────────────────────────────────────────────────
def patch_bot_py():
    edits = [
        (
            "                    if exit_reason == \"TIME\":\n"
            "                        emoji = \"⏱ TIME EXIT\"\n"
            "                        ec    = \"bold yellow\" if pnl_usd >= 0 else \"bold red\"\n"
            "                    else:\n"
            "                        emoji = \"💰 WIN\" if pnl_usd > 0 else \"💸 LOSS\"\n"
            "                        ec    = \"bold green\" if pnl_usd > 0 else \"bold red\"\n",

            "                    if exit_reason == \"TIME\":\n"
            "                        emoji = \"⏱ TIME EXIT\"\n"
            "                        ec    = \"bold yellow\" if pnl_usd >= 0 else \"bold red\"\n"
            "                    elif pnl_usd == 0:\n"
            "                        emoji = \"➖ BREAKEVEN\"  # added by patch v18 — was mislabeled LOSS\n"
            "                        ec    = \"bold yellow\"\n"
            "                    else:\n"
            "                        emoji = \"💰 WIN\" if pnl_usd > 0 else \"💸 LOSS\"\n"
            "                        ec    = \"bold green\" if pnl_usd > 0 else \"bold red\"\n",

            "bot.py console WIN/LOSS/BREAKEVEN labeling",
        ),
    ]
    patch_file("bot.py", edits, marker="added by patch v18 — was mislabeled LOSS")


# ─────────────────────────────────────────────────────────────────────────
# 4. telegram_notify.py — same fix for the close notification
# ─────────────────────────────────────────────────────────────────────────
def patch_telegram_notify_py():
    edits = [
        (
            "    if result == \"TP\" or pnl > 0:\n"
            "        emoji   = \"💰\"\n"
            "        header  = \"WIN\"\n"
            "        pnl_str = f\"+${pnl:.2f}\"\n"
            "    elif result == \"MANUAL\":\n"
            "        emoji   = \"⛔\"\n"
            "        header  = \"MANUAL CLOSE\"\n"
            "        pnl_str = f\"{'+' if pnl >= 0 else ''}${pnl:.2f}\"\n"
            "    else:\n"
            "        emoji   = \"💸\"\n"
            "        header  = \"LOSS\"\n",

            "    if result == \"TP\" or pnl > 0:\n"
            "        emoji   = \"💰\"\n"
            "        header  = \"WIN\"\n"
            "        pnl_str = f\"+${pnl:.2f}\"\n"
            "    elif result == \"MANUAL\":\n"
            "        emoji   = \"⛔\"\n"
            "        header  = \"MANUAL CLOSE\"\n"
            "        pnl_str = f\"{'+' if pnl >= 0 else ''}${pnl:.2f}\"\n"
            "    elif pnl == 0:\n"
            "        emoji   = \"➖\"  # added by patch v18 — was mislabeled LOSS\n"
            "        header  = \"BREAKEVEN\"\n"
            "        pnl_str = f\"${pnl:.2f}\"\n"
            "    else:\n"
            "        emoji   = \"💸\"\n"
            "        header  = \"LOSS\"\n",

            "telegram_notify.py WIN/LOSS/BREAKEVEN labeling",
        ),
    ]
    patch_file("telegram_notify.py", edits, marker="added by patch v18 — was mislabeled LOSS\n        header  = \"BREAKEVEN\"")


def main():
    print(f"GeeTools Trader patch v18 — running in: {ROOT}\n")

    patch_config_yaml()
    patch_risk_py()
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
    print("Breakeven now locks in a small real profit instead of an exact wash,")
    print("and a scratch trade will show as BREAKEVEN, not LOSS.")


if __name__ == "__main__":
    main()
