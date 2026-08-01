#!/usr/bin/env python3
"""
GeeTools Trader — Patch: Widen Telegram pre-block tables (copy-icon overlap)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder:

    python apply_patch_pre_block_width_fix.py

What's happening, confirmed from your screenshot: that's not a data bug —
it's Telegram's own UI. Any <pre> (monospace/code) block gets a small
"copy code" icon automatically overlaid in its top-right corner by the
Telegram client itself (you can see it clearly in your other screenshots
as a small "</>" glyph on the Breakdown and Stop/Target tables). The
TRADE OPENED message's Entry/Stop/Target table is narrow enough that the
icon's corner position lands directly on the last digit of the entry
price instead of in clear space next to it.

The fix: widen every <pre> table's numeric column so the rendered block
is wider, giving the icon room in the corner instead of overlapping the
first line's content.

Being upfront about a real limitation: I can verify the string formatting
and alignment is correct (and did, before shipping this) — but I don't
have a live Telegram client to render against, so I can't personally
confirm the exact pixel clearance from the icon. Please check this one
against a real message after applying, the same way you caught the
original overlap.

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


def patch_telegram_notify_py():
    edits = [
        # ── notify_trade_open — the one in your screenshot ──────────────────
        (
            "        f\"{'Entry':<8}{entry:>12,.4f}\\n\"\n"
            "        f\"{'Stop':<8}{sl:>12,.4f}\\n\"\n"
            "        f\"{'Target':<8}{tp1:>12,.4f}\"\n",

            "        f\"{'Entry':<8}{entry:>18,.4f}\\n\"\n"
            "        f\"{'Stop':<8}{sl:>18,.4f}\\n\"\n"
            "        f\"{'Target':<8}{tp1:>18,.4f}\"\n",

            "widen notify_trade_open table",
        ),
        # ── notify_trade_close ──────────────────────────────────────────────
        (
            "        f\"{'Entry':<8}{entry:>12,.4f}\\n\"\n"
            "        f\"{'Exit':<8}{exit_p:>12,.4f}\\n\"\n"
            "        f\"{'P&L':<8}{pnl_str:>12}\"\n",

            "        f\"{'Entry':<8}{entry:>18,.4f}\\n\"\n"
            "        f\"{'Exit':<8}{exit_p:>18,.4f}\\n\"\n"
            "        f\"{'P&L':<8}{pnl_str:>18}\"\n",

            "widen notify_trade_close table",
        ),
        # ── notify_active_trade_status (heartbeat) ──────────────────────────
        (
            "            f\"{'Entry':<8}{entry:>12,.4f}\\n\"\n"
            "            f\"{'Now':<8}{current:>12,.4f}\\n\"\n"
            "            f\"{'Stop':<8}{sl:>12,.4f}\\n\"\n"
            "            f\"{'Target':<8}{tp:>12,.4f}\\n\"\n"
            "            f\"{'P&L':<8}{trade_pnl_str:>12}\"\n",

            "            f\"{'Entry':<8}{entry:>18,.4f}\\n\"\n"
            "            f\"{'Now':<8}{current:>18,.4f}\\n\"\n"
            "            f\"{'Stop':<8}{sl:>18,.4f}\\n\"\n"
            "            f\"{'Target':<8}{tp:>18,.4f}\\n\"\n"
            "            f\"{'P&L':<8}{trade_pnl_str:>18}\"\n",

            "widen heartbeat table",
        ),
        # ── notify_daily_summary ─────────────────────────────────────────────
        (
            "        f\"{'Trades':<14}{tf:>8}\\n\"\n"
            "        f\"{'Win Rate':<14}{wr:>7.0f}%\\n\"\n"
            "        f\"{'Profit Factor':<14}{pf:>8.2f}\\n\"\n"
            "        f\"{'Best Trade':<14}{best_str:>8}\\n\"\n"
            "        f\"{'Worst Trade':<14}{worst_str:>8}\"\n",

            "        f\"{'Trades':<14}{tf:>12}\\n\"\n"
            "        f\"{'Win Rate':<14}{wr:>11.0f}%\\n\"\n"
            "        f\"{'Profit Factor':<14}{pf:>12.2f}\\n\"\n"
            "        f\"{'Best Trade':<14}{best_str:>12}\\n\"\n"
            "        f\"{'Worst Trade':<14}{worst_str:>12}\"\n",

            "widen daily summary table",
        ),
        # ── _build_rich_status — indicators table ───────────────────────────
        (
            "            lines.append(f\"{'RSI':<8}{ind.get('rsi', 0):>10.1f}\")\n"
            "            lines.append(f\"{'ADX':<8}{ind.get('adx', 0):>10.1f}\")\n"
            "            lines.append(f\"{'MACD':<8}{ind.get('macd_hist', 0):>+10.5f}\")\n"
            "            lines.append(f\"{'ATR':<8}{ind.get('atr', 0):>10.4f}\")\n"
            "            lines.append(f\"{'VWAP':<8}{vwap_str:>10}\")\n"
            "            lines.append(f\"{'Vol':<8}{ind.get('vol_ratio', 0):>9.2f}x\")\n"
            "            lines.append(f\"{'Stoch':<8}{stoch_str:>10}\")\n"
            "            lines.append(f\"{'Mom':<8}{ind.get('momentum', 0):>+9.2f}%\")\n",

            "            lines.append(f\"{'RSI':<8}{ind.get('rsi', 0):>16.1f}\")\n"
            "            lines.append(f\"{'ADX':<8}{ind.get('adx', 0):>16.1f}\")\n"
            "            lines.append(f\"{'MACD':<8}{ind.get('macd_hist', 0):>+16.5f}\")\n"
            "            lines.append(f\"{'ATR':<8}{ind.get('atr', 0):>16.4f}\")\n"
            "            lines.append(f\"{'VWAP':<8}{vwap_str:>16}\")\n"
            "            lines.append(f\"{'Vol':<8}{ind.get('vol_ratio', 0):>15.2f}x\")\n"
            "            lines.append(f\"{'Stoch':<8}{stoch_str:>16}\")\n"
            "            lines.append(f\"{'Mom':<8}{ind.get('momentum', 0):>+15.2f}%\")\n",

            "widen status indicators table",
        ),
        # ── _build_rich_status — breakdown table ────────────────────────────
        (
            "                lines.append(f\"{label:<14}{v:>6.0f}%\")\n",

            "                lines.append(f\"{label:<14}{v:>12.0f}%\")\n",

            "widen status breakdown table",
        ),
        # ── _build_rich_status — open-trade table ───────────────────────────
        (
            "            lines.append(f\"{'Stop':<8}{sl:>12,.4f}\")\n"
            "            lines.append(f\"{'Target':<8}{tp:>12,.4f}\")\n"
            "            lines.append(f\"{'uPnL':<8}{upnl_str:>12}\")\n",

            "            lines.append(f\"{'Stop':<8}{sl:>18,.4f}\")\n"
            "            lines.append(f\"{'Target':<8}{tp:>18,.4f}\")\n"
            "            lines.append(f\"{'uPnL':<8}{upnl_str:>18}\")\n",

            "widen status open-trade table",
        ),
    ]
    patch_file("telegram_notify.py", edits, marker="entry:>18,.4f")


def main():
    print(f"GeeTools Trader pre-block width fix — running in: {ROOT}\n")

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
    print("Every table is wider now, giving Telegram's copy-code icon room in the")
    print("corner. Check a real message afterward to confirm the overlap is gone —")
    print("I verified the formatting is correct, but couldn't render it myself.")


if __name__ == "__main__":
    main()
