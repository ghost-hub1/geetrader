#!/usr/bin/env python3
"""
GeeTools Trader — Patch: Visual differentiation for piled-up messages
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder:

    python apply_patch_message_differentiation.py

Being upfront about a real platform limit before explaining the fix:
Telegram does not let bots set custom background colors per message —
that's controlled entirely by each person's own app theme, not something
a bot can touch, regardless of what HTML is sent. So "different
backgrounds" isn't achievable exactly as asked.

The closest real equivalent Telegram DOES support (confirmed: Bot API
7.0+) is <blockquote> — it renders as a distinct colored side-bar with a
tinted background box around the wrapped text, which is the actual
closest thing to "this message looks like its own bounded card" that the
platform allows. This wraps the key-facts summary line(s) of the two
messages that pile up most — TRADE OPENED and TRADE CLOSED — in a
blockquote, giving each one a visually distinct colored block instead of
plain running text.

Scoped to these two message types for now, rather than all of them at
once, given how much has already changed this session — happy to extend
the same treatment to the others (heartbeat, risk warnings, daily
summary) once you've seen how this looks and want more.

One honest limit on testing: I can verify the HTML this generates is
well-formed per Telegram's documented tag rules, and I did — but I don't
have a way to send a live Telegram message and see the actual rendered
result from this environment. Please check the very next trade
notification after applying this and let me know if it looks right.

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
        # ── notify_trade_open — wrap the key-facts summary in a blockquote ──────
        (
            "        f\"</pre>\\n\"\n"
            "        f\"🎯 Confidence: <b>{confidence:.0f}%</b>\\n\"\n"
            "        f\"💵 Risk: <b>${risk:.2f}</b>\\n\"\n"
            "        f\"{'🕐 ' + session_name + chr(10) if session_name else ''}\"\n"
            "        f\"\\n<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n"
            "    )\n"
            "    send(msg, key=\"trade_open\", rate_limit=30)\n",

            "        f\"</pre>\\n\"\n"
            "        f\"<blockquote>\"  # added — distinct colored block, closest Telegram allows to a different background\n"
            "        f\"🎯 Confidence: <b>{confidence:.0f}%</b>\\n\"\n"
            "        f\"💵 Risk: <b>${risk:.2f}</b>\\n\"\n"
            "        f\"{'🕐 ' + session_name if session_name else ''}\"\n"
            "        f\"</blockquote>\\n\"\n"
            "        f\"\\n<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n"
            "    )\n"
            "    send(msg, key=\"trade_open\", rate_limit=30)\n",

            "wrap trade_open summary in blockquote",
        ),
        # ── notify_trade_close — wrap balance/stats summary in a blockquote ─────
        (
            "        f\"</pre>\\n\"\n"
            "        f\"⚖️ Balance: <b>${balance:,.2f}</b>\\n\"\n"
            "    )\n"
            "    if stats:\n"
            "        wr = stats.get('win_rate', 0)\n"
            "        tf = stats.get('total_trades', 0)\n"
            "        pf = stats.get('profit_factor', 0)\n"
            "        msg += f\"📊 WR {wr:.0f}%  ·  Trades {tf}  ·  PF {pf:.2f}\\n\"\n"
            "\n"
            "    msg += f\"\\n<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n",

            "        f\"</pre>\\n\"\n"
            "        f\"<blockquote>\"  # added — distinct colored block, closest Telegram allows to a different background\n"
            "        f\"⚖️ Balance: <b>${balance:,.2f}</b>\"\n"
            "    )\n"
            "    if stats:\n"
            "        wr = stats.get('win_rate', 0)\n"
            "        tf = stats.get('total_trades', 0)\n"
            "        pf = stats.get('profit_factor', 0)\n"
            "        msg += f\"\\n📊 WR {wr:.0f}%  ·  Trades {tf}  ·  PF {pf:.2f}\"\n"
            "    msg += \"</blockquote>\\n\"\n"
            "\n"
            "    msg += f\"\\n<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n",

            "wrap trade_close summary in blockquote",
        ),
    ]
    patch_file("telegram_notify.py", edits, marker="distinct colored block, closest Telegram allows to a different background")


def main():
    print(f"GeeTools Trader message-differentiation patch — running in: {ROOT}\n")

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
    print("TRADE OPENED and TRADE CLOSED messages now have a colored blockquote")
    print("block around their key facts. Check the next real message and let me")
    print("know if you want the same treatment on the other message types too.")


if __name__ == "__main__":
    main()
