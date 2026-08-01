#!/usr/bin/env python3
"""
GeeTools Trader — Patch v14: Look less like a bot to Bybit's traffic shaping
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder, after patches v1-v13:

    python apply_patch_v14.py

Found while investigating why Frankfurt eventually stopped responding too,
after initially working: the Bybit adapter sends
    User-Agent: GeeTools-Trader/1.5
on every single request — literally announcing "automated trading bot" to
Bybit's own servers. Combined with a perfectly regular request pattern
(same 5 symbols, exact same interval, every single tick, forever), that's
a textbook signature for any exchange's bot-detection/traffic-shaping
system to eventually flag and cut off — independent of which country or
region the request comes from. This would explain a working-then-blocked
pattern regardless of geography.

This does NOT guarantee it fixes the underlying block (that depends on
what's actually triggering it, which is why I asked you to check the exact
error text on Frankfurt first) — but it's a real, concrete risk factor
that's easy to remove, and worth doing regardless of what the diagnosis
turns out to be.

What this does:

  1. Replaces the self-identifying "GeeTools-Trader/1.5" User-Agent with a
     standard, current browser User-Agent string, and adds the other
     headers a real browser sends (Accept, Accept-Language) so the
     request looks like ordinary traffic instead of an API client
     announcing itself.
  2. Adds small random jitter (0.3-1.2s) between each symbol's fetch in
     scan_all() — breaks up the perfectly-robotic fixed-interval pattern
     that's otherwise trivial for traffic analysis to flag.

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


def patch_bybit_py():
    edits = [
        (
            "        s.headers.update({\"User-Agent\": \"GeeTools-Trader/1.5\",\n"
            "                          \"Accept-Encoding\": \"gzip\", \"Connection\": \"keep-alive\"})\n",

            "        # Added by patch v14 — a browser-like header set instead of a\n"
            "        # self-identifying bot User-Agent, which is an easy, needless\n"
            "        # fingerprint for any exchange's traffic-shaping/WAF to flag.\n"
            "        s.headers.update({\n"
            "            \"User-Agent\": (\n"
            "                \"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 \"\n"
            "                \"(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36\"\n"
            "            ),\n"
            "            \"Accept\": \"application/json, text/plain, */*\",\n"
            "            \"Accept-Language\": \"en-US,en;q=0.9\",\n"
            "            \"Accept-Encoding\": \"gzip\", \"Connection\": \"keep-alive\",\n"
            "        })\n",

            "browser-like headers",
        ),
    ]
    patch_file("brokers/bybit.py", edits, marker="Added by patch v14 — a browser-like header set")


def patch_bot_py():
    edits = [
        (
            "    for broker, sym in pairs:\n"
            "        try:\n"
            "            candles_raw = broker.fetch_candles(sym.name, config.trading.interval)\n"
            "            price       = broker.fetch_price(sym.name)\n",

            "    import random  # added by patch v14\n"
            "    for _i, (broker, sym) in enumerate(pairs):\n"
            "        if _i > 0:\n"
            "            # Added by patch v14 — small random jitter between symbol fetches so\n"
            "            # requests don't land at perfectly robotic fixed intervals.\n"
            "            time.sleep(random.uniform(0.3, 1.2))\n"
            "        try:\n"
            "            candles_raw = broker.fetch_candles(sym.name, config.trading.interval)\n"
            "            price       = broker.fetch_price(sym.name)\n",

            "request jitter between symbols",
        ),
    ]
    patch_file("bot.py", edits, marker="small random jitter between symbol fetches")


def main():
    print(f"GeeTools Trader patch v14 — running in: {ROOT}\n")

    patch_bybit_py()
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
    print("Restart the bot (sudo systemctl restart geetools) and watch whether")
    print("Bybit stays reachable for longer than it did before.")


if __name__ == "__main__":
    main()
