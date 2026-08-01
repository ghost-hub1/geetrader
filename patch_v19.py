#!/usr/bin/env python3
"""
GeeTools Trader — Patch v19: Fix dashboard's WIN/LOSS badges (checked exit
reason instead of actual P&L)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder, after patches v1-v18:

    python apply_patch_v19.py

Confirmed from your screenshots: XRP/USDT SELL +$31.79, XRP/USDT SELL
+$31.69, and ETH/USDT BUY +$42.93 were all labeled LOSS in the Trade
History table and notification feed, despite being genuinely profitable.
Traced to the exact line in dashboard.html:

    const res = t.result === 'TP' ? WIN : LOSS;

This checks the EXIT REASON (did it close via take-profit specifically),
not the actual profit/loss. A trailing stop can absolutely close a trade
profitably via "SL" (the stop follows price up and gets hit after locking
in real gains) — but this logic labeled anything that wasn't a literal TP
exit as a LOSS, regardless of real P&L. Same bug existed in the
notification feed's emoji/label right below it.

This is purely a DASHBOARD DISPLAY bug — confirmed the underlying stats
(Win Rate, Win/Loss Distribution chart, Avg Win/Loss, Profit Factor) all
read from server-computed values that were never affected by this and
are correct. Your actual win count is higher than the Trade History table
made it look; the aggregate numbers elsewhere on the dashboard were right
the whole time.

What this does: both spots now check the real t.pnl value — WIN if
positive, BREAKEVEN if exactly zero (matches the v18 backend fix), LOSS
only if actually negative.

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


def patch_dashboard_html():
    edits = [
        (
            ".badge-win  { color:var(--green2); }\n"
            ".badge-loss { color:var(--red2); }\n",

            ".badge-win  { color:var(--green2); }\n"
            ".badge-loss { color:var(--red2); }\n"
            ".badge-be   { color:var(--amber); }  /* added by patch v19 */\n",

            "badge-be CSS class",
        ),
        (
            "      const res = t.result === 'TP' ? '<span class=\"badge-win\">WIN</span>' : '<span class=\"badge-loss\">LOSS</span>';\n",

            "      // Fixed by patch v19 — was checking exit reason (t.result==='TP') instead\n"
            "      // of actual P&L, so a profitable trailing-stop exit via \"SL\" showed LOSS.\n"
            "      const res = t.pnl > 0 ? '<span class=\"badge-win\">WIN</span>'\n"
            "                : t.pnl === 0 ? '<span class=\"badge-be\">BREAKEVEN</span>'\n"
            "                : '<span class=\"badge-loss\">LOSS</span>';\n",

            "trade table WIN/LOSS/BREAKEVEN by real pnl",
        ),
        (
            "      const type = t.result === 'TP' ? 'win' : 'loss';\n"
            "      addNotif(`${t.result === 'TP' ? '💰' : '💸'} ${t.symbol} ${t.direction} ${t.result} | ${fmtSigned(t.pnl)}`, type);\n",

            "      // Fixed by patch v19 — same real-pnl check as the trade table\n"
            "      const type = t.pnl > 0 ? 'win' : t.pnl === 0 ? 'breakeven' : 'loss';\n"
            "      const _emoji = t.pnl > 0 ? '💰' : t.pnl === 0 ? '➖' : '💸';\n"
            "      const _label = t.pnl > 0 ? 'WIN' : t.pnl === 0 ? 'BREAKEVEN' : 'LOSS';\n"
            "      addNotif(`${_emoji} ${t.symbol} ${t.direction} ${_label} | ${fmtSigned(t.pnl)}`, type);\n",

            "notification feed WIN/LOSS/BREAKEVEN by real pnl",
        ),
    ]
    patch_file("dashboard.html", edits, marker="was checking exit reason (t.result==='TP') instead")


def main():
    print(f"GeeTools Trader patch v19 — running in: {ROOT}\n")

    patch_dashboard_html()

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
    print("Reload the dashboard — Trade History and the notification feed will now")
    print("label trades WIN/LOSS/BREAKEVEN by their actual P&L, not exit reason.")


if __name__ == "__main__":
    main()
