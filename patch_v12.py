#!/usr/bin/env python3
"""
GeeTools Trader — Patch v12: Stop the browser from caching dashboard.html
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder, after patches v1-v11:

    python apply_patch_v12.py

Likely explanation for "still won't scroll after the fix": server.py's
/data/*.json routes already explicitly disable caching (Cache-Control:
no-cache, no-store), but the route serving dashboard.html ITSELF has no
cache headers at all. Flask's send_file() falls back to conditional
caching (Last-Modified/ETag) in that case, and mobile Safari/Chrome are
aggressive about caching same-origin HTML on a plain reload. The v10/v11
CSS fixes were verified correct with a real headless browser — so if it's
still not scrolling after applying them, the most likely explanation is
your phone is still showing a cached copy of the OLD file from before the
fix, not that the fix didn't work.

What this does: adds the same no-cache headers to the "/" route that the
JSON endpoints already have, so the browser re-fetches dashboard.html on
every load from now on.

IMPORTANT — this alone won't un-cache what's already cached on your phone
from before. After running this, you still need to force ONE hard refresh:

  Safari (iOS):  Settings app -> Safari -> Advanced -> Website Data ->
                 search "localhost" -> Delete. Then reload the page.
                 (A normal pull-to-refresh is NOT guaranteed to bypass
                 Safari's HTTP cache for a same-URL reload.)

  Chrome (iOS):  Same underlying engine as Safari on iOS (WebKit) — same
                 steps apply via Settings -> Chrome -> or clear Chrome's
                 own cache from within the app: Chrome menu -> Settings ->
                 Privacy -> Clear Browsing Data -> Cached Images and Files.

After that one-time clear, this patch ensures it won't happen again.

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


def patch_server_py():
    edits = [
        (
            "@app.route(\"/\")\n"
            "def index():\n"
            "    return send_file(DASH_HTML)\n",

            "@app.route(\"/\")\n"
            "def index():\n"
            "    # Added by patch v12 — without this, browsers (mobile Safari/Chrome\n"
            "    # especially) can cache this page on a plain reload, meaning CSS/JS\n"
            "    # fixes never actually reach the phone until a hard cache clear.\n"
            "    resp = send_file(DASH_HTML)\n"
            "    resp.headers[\"Cache-Control\"] = \"no-cache, no-store, must-revalidate\"\n"
            "    resp.headers[\"Pragma\"] = \"no-cache\"\n"
            "    resp.headers[\"Expires\"] = \"0\"\n"
            "    return resp\n",

            "no-cache headers on index route",
        ),
    ]
    patch_file("server.py", edits, marker="Added by patch v12")


def main():
    print(f"GeeTools Trader patch v12 — running in: {ROOT}\n")

    patch_server_py()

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
    print("Restart the bot so Flask picks up the change, THEN do a one-time cache")
    print("clear on your phone (see the script's docstring for exact steps) before")
    print("reloading the dashboard.")


if __name__ == "__main__":
    main()
