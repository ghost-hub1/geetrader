#!/usr/bin/env python3
"""
GeeTools Trader — Patch v16: Fix Broker Health "Requests: 0" always showing
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder, after patches v1-v15:

    python apply_patch_v16.py

Found while checking your screenshots: Broker Health showed Latency 164ms
and Success Rate 100% (both real, correctly computed) but Requests: 0 —
which is impossible if a success rate was actually computed. Root cause:
both brokers' health_dict() USE self.total_requests internally to compute
success_rate, but never actually include total_requests as its own field
in the dict they return. The dashboard reads `b.total_requests`, gets
undefined every time, and falls back to displaying 0 — regardless of how
many real requests were made.

This is purely a display bug — it never affected trading, risk, or
anything else, just this one stat.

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
            "            \"success_rate\":     round(self.total_success / max(self.total_requests, 1) * 100, 1),\n"
            "            \"consecutive_fails\": self.consecutive_fails,\n"
            "            \"last_success\":     self.last_success.isoformat() if self.last_success else None,\n",

            "            \"success_rate\":     round(self.total_success / max(self.total_requests, 1) * 100, 1),\n"
            "            \"total_requests\":   self.total_requests,  # added by patch v16 — was computed but never exposed\n"
            "            \"consecutive_fails\": self.consecutive_fails,\n"
            "            \"last_success\":     self.last_success.isoformat() if self.last_success else None,\n",

            "expose total_requests in bybit health_dict",
        ),
    ]
    patch_file("brokers/bybit.py", edits, marker="added by patch v16 — was computed but never exposed")


def patch_oanda_py():
    edits = [
        (
            "            \"success_rate\":       round(self.total_success / max(self.total_requests, 1) * 100, 1),\n"
            "            \"consecutive_fails\":  self.consecutive_fails,\n"
            "        }\n",

            "            \"success_rate\":       round(self.total_success / max(self.total_requests, 1) * 100, 1),\n"
            "            \"total_requests\":     self.total_requests,  # added by patch v16 — was computed but never exposed\n"
            "            \"consecutive_fails\":  self.consecutive_fails,\n"
            "        }\n",

            "expose total_requests in oanda health_dict",
        ),
    ]
    patch_file("brokers/oanda.py", edits, marker="added by patch v16 — was computed but never exposed")


def main():
    print(f"GeeTools Trader patch v16 — running in: {ROOT}\n")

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
    print("Broker Health's Requests counter should now show a real, growing number.")


if __name__ == "__main__":
    main()
