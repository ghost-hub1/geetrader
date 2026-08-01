#!/usr/bin/env python3
"""
GeeTools Trader — Patch: Price-fetch diagnostic logging (observational only)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder:

    python apply_patch_price_fetch_diagnostics.py

Purely observational — changes NOTHING about trading behavior, position
sizing, or entries/exits. This only adds a log line every time the bot
fetches a live price, recording the price itself, the exchange's own
reported server timestamp, your VPS's local time, and the request
latency.

Why this helps settle the ETH/USDT question: if the exact same price
shows up again with a DIFFERENT server timestamp each time, that's real
evidence of genuine market stillness (the price just hadn't moved). If it
shows up with the SAME server timestamp reported twice, that's evidence
something between the bot and the exchange is serving a stale response —
a different problem, worth investigating separately if it recurs.

Logged at INFO level (not DEBUG) specifically so it shows up in the same
`journalctl -u geetools` command you already use — DEBUG-level messages
only go to the log file, not the console/journalctl output, so INFO is
the right choice here to keep this in your existing workflow.

Covers both brokers: Bybit (crypto — where ETH/USDT happened) and OANDA
(forex/Gold — where the original XAU/USD double-loss happened), since
either could show the same pattern.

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
            "    def fetch_price(self, symbol: str) -> Optional[float]:\n"
            "        data = self._get(\"/v5/market/tickers\", {\"category\": \"spot\", \"symbol\": symbol})\n"
            "        if not data:\n"
            "            return None\n"
            "        return float(data[\"result\"][\"list\"][0][\"lastPrice\"])\n",

            "    def fetch_price(self, symbol: str) -> Optional[float]:\n"
            "        data = self._get(\"/v5/market/tickers\", {\"category\": \"spot\", \"symbol\": symbol})\n"
            "        if not data:\n"
            "            return None\n"
            "        price = float(data[\"result\"][\"list\"][0][\"lastPrice\"])\n"
            "        # Added — observational only, no behavior change. Logs the exchange's\n"
            "        # own reported server timestamp alongside the price, so a repeated\n"
            "        # identical price can be checked: different server_time each call\n"
            "        # means genuine market stillness; identical server_time means\n"
            "        # something is serving a stale response.\n"
            "        log.runtime.info(\n"
            "            f\"[PriceFetch] {symbol} price={price} bybit_server_time={data.get('time')} \"\n"
            "            f\"local_time={datetime.now().isoformat()} latency_ms={self.latency_ms}\"\n"
            "        )\n"
            "        return price\n",

            "add diagnostic logging to Bybit fetch_price",
        ),
    ]
    patch_file("brokers/bybit.py", edits, marker="Added — observational only, no behavior change. Logs the exchange's")


def patch_oanda_py():
    edits = [
        (
            "    def fetch_price(self, symbol: str) -> Optional[float]:\n"
            "        if not self.is_configured():\n"
            "            return None\n"
            "        data = self._get(f\"/v3/instruments/{symbol}/candles\",\n"
            "                         {\"granularity\": \"S5\", \"count\": 1, \"price\": \"M\"})\n"
            "        if not data or not data.get(\"candles\"):\n"
            "            return None\n"
            "        try:\n"
            "            return float(data[\"candles\"][-1][\"mid\"][\"c\"])\n"
            "        except (KeyError, IndexError):\n"
            "            return None\n",

            "    def fetch_price(self, symbol: str) -> Optional[float]:\n"
            "        if not self.is_configured():\n"
            "            return None\n"
            "        data = self._get(f\"/v3/instruments/{symbol}/candles\",\n"
            "                         {\"granularity\": \"S5\", \"count\": 1, \"price\": \"M\"})\n"
            "        if not data or not data.get(\"candles\"):\n"
            "            return None\n"
            "        try:\n"
            "            price = float(data[\"candles\"][-1][\"mid\"][\"c\"])\n"
            "            # Added — observational only, no behavior change. Same diagnostic\n"
            "            # as the Bybit side: logs OANDA's own reported candle timestamp\n"
            "            # alongside the price, to distinguish genuine market stillness\n"
            "            # from a possibly-stale response.\n"
            "            log.runtime.info(\n"
            "                f\"[PriceFetch] {symbol} price={price} \"\n"
            "                f\"oanda_candle_time={data['candles'][-1].get('time')} \"\n"
            "                f\"local_time={datetime.now().isoformat()} latency_ms={self.latency_ms}\"\n"
            "            )\n"
            "            return price\n"
            "        except (KeyError, IndexError):\n"
            "            return None\n",

            "add diagnostic logging to OANDA fetch_price",
        ),
    ]
    patch_file("brokers/oanda.py", edits, marker="Added — observational only, no behavior change. Same diagnostic")


def main():
    print(f"GeeTools Trader price-fetch diagnostics — running in: {ROOT}\n")

    patch_bybit_py()
    patch_oanda_py()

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
    print("Purely observational — no trading behavior changed. Watch for")
    print("[PriceFetch] lines in journalctl if this pattern recurs.")


if __name__ == "__main__":
    main()
