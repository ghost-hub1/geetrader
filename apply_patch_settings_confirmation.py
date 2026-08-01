#!/usr/bin/env python3
"""
GeeTools Trader — Patch: Confirmation on every settings change
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder:

    python apply_patch_settings_confirmation.py

Covers Style, Schedule, Market Mode, and Pause/Resume — on both ends:

Telegram: uses Telegram's own native callback-answer popup (a small toast
that appears the instant you tap the button) showing the actual new
value, e.g. "✅ Style: Day Trade" — not just a silent menu refresh.

Dashboard: the generic "Setting change sent" message is replaced with a
specific one reflecting the real new value read back after the change
lands, e.g. "✅ Market: Crypto Only" instead of a vague acknowledgment.

/exclude and /include already had their own specific confirmations from
an earlier patch, so those aren't touched here — this fills in the one
real gap, which was the settings-menu toggles.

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
        # ── _answer_callback: optional toast text ───────────────────────────────
        (
            "    def _answer_callback(self, callback_id: str):\n"
            "        try:\n"
            "            requests.post(f\"{TELEGRAM_API}{self.token}/answerCallbackQuery\",\n"
            "                          json={\"callback_query_id\": callback_id}, timeout=8)\n"
            "        except Exception:\n"
            "            pass\n",

            "    def _answer_callback(self, callback_id: str, text: str = None):\n"
            "        \"\"\"text added — shows as a small native toast popup at the top of\n"
            "        the screen the instant the button is tapped, without sending a new\n"
            "        chat message. Existing callers passing no text are unaffected.\"\"\"\n"
            "        try:\n"
            "            _payload = {\"callback_query_id\": callback_id}\n"
            "            if text:\n"
            "                _payload[\"text\"] = text\n"
            "            requests.post(f\"{TELEGRAM_API}{self.token}/answerCallbackQuery\",\n"
            "                          json=_payload, timeout=8)\n"
            "        except Exception:\n"
            "            pass\n",

            "add optional toast text to _answer_callback",
        ),
        # ── settings toggles: fetch new state, build a specific toast ───────────
        (
            "        if data == \"settings:style\" and self.cycle_style_fn:\n"
            "            self.cycle_style_fn()\n"
            "        elif data == \"settings:sched\" and self.toggle_schedule_fn:\n"
            "            self.toggle_schedule_fn()\n"
            "        elif data == \"settings:market\" and self.cycle_market_mode_fn:\n"
            "            self.cycle_market_mode_fn()\n"
            "        elif data == \"settings:pause\" and self.toggle_pause_fn:\n"
            "            self.toggle_pause_fn()\n",

            "        _settings_toast = None  # added — confirmation text for the toggles below\n"
            "        _style_labels  = {\"scalp\": \"Scalp\", \"day_trade\": \"Day Trade\", \"swing_trade\": \"Swing\"}\n"
            "        _market_labels = {\"both\": \"Crypto + Forex\", \"crypto_only\": \"Crypto Only\", \"forex_only\": \"Forex Only\"}\n"
            "        if data == \"settings:style\" and self.cycle_style_fn:\n"
            "            self.cycle_style_fn()\n"
            "            _s = self.get_settings_fn() if self.get_settings_fn else {}\n"
            "            _settings_toast = f\"✅ Style: {_style_labels.get(_s.get('trading_style'), _s.get('trading_style', '?'))}\"\n"
            "        elif data == \"settings:sched\" and self.toggle_schedule_fn:\n"
            "            self.toggle_schedule_fn()\n"
            "            _s = self.get_settings_fn() if self.get_settings_fn else {}\n"
            "            _settings_toast = f\"✅ Schedule: {str(_s.get('schedule_mode', '?')).upper()}\"\n"
            "        elif data == \"settings:market\" and self.cycle_market_mode_fn:\n"
            "            self.cycle_market_mode_fn()\n"
            "            _s = self.get_settings_fn() if self.get_settings_fn else {}\n"
            "            _settings_toast = f\"✅ Market: {_market_labels.get(_s.get('market_mode'), _s.get('market_mode', '?'))}\"\n"
            "        elif data == \"settings:pause\" and self.toggle_pause_fn:\n"
            "            self.toggle_pause_fn()\n"
            "            _s = self.get_settings_fn() if self.get_settings_fn else {}\n"
            "            _settings_toast = f\"✅ Trading: {'Paused' if _s.get('paused') else 'Active'}\"\n",

            "fetch new settings state and build confirmation toast",
        ),
        # ── use the toast text when answering the callback ──────────────────────
        (
            "        # \"settings:refresh\" falls through — just re-renders current state\n"
            "\n"
            "        if cb_id:\n"
            "            self._answer_callback(cb_id)\n"
            "        if message_id:\n"
            "            self._edit_message(message_id, self._settings_text(), self._settings_keyboard())\n",

            "        # \"settings:refresh\" falls through — just re-renders current state\n"
            "\n"
            "        if cb_id:\n"
            "            self._answer_callback(cb_id, text=_settings_toast)  # added — shows the confirmation toast\n"
            "        if message_id:\n"
            "            self._edit_message(message_id, self._settings_text(), self._settings_keyboard())\n",

            "pass confirmation toast text to answer_callback",
        ),
    ]
    patch_file("telegram_notify.py", edits, marker="shows as a small native toast popup at the top of")


def patch_dashboard_html():
    edits = [
        (
            "async function sendSetting(cmd) {\n"
            "  // Added by patch v21 — same pipe as Force Scan/Close Trade, just new command names\n"
            "  const ok = await sendCommand(cmd);\n"
            "  addNotif(ok ? '⚙️ Setting change sent' : '⚙️ Queued (bot connecting…)', 'info');\n"
            "  setTimeout(() => { if (typeof refreshNow === 'function') refreshNow(); }, 600);\n"
            "}\n",

            "async function sendSetting(cmd) {\n"
            "  // Added by patch v21 — same pipe as Force Scan/Close Trade, just new command names\n"
            "  const ok = await sendCommand(cmd);\n"
            "  if (!ok) {\n"
            "    addNotif('⚙️ Queued (bot connecting…)', 'info');\n"
            "    return;\n"
            "  }\n"
            "  if (typeof refreshNow === 'function') refreshNow();\n"
            "  // Added — after the refresh has had time to land, confirm with the\n"
            "  // ACTUAL new value read back from the settings card, not a generic message.\n"
            "  setTimeout(() => {\n"
            "    const labels = {\n"
            "      cycle_style:       () => `📊 Style: ${el('set-style') ? el('set-style').textContent : '—'}`,\n"
            "      cycle_schedule:    () => `🕐 Schedule: ${el('set-schedule') ? el('set-schedule').textContent : '—'}`,\n"
            "      cycle_market_mode: () => `🌐 Market: ${el('set-market') ? el('set-market').textContent : '—'}`,\n"
            "      toggle_pause:      () => `⏸ Trading: ${el('set-pause') ? el('set-pause').textContent : '—'}`,\n"
            "    };\n"
            "    const text = labels[cmd] ? labels[cmd]() : 'Setting applied';\n"
            "    addNotif(`✅ ${text}`, 'info');\n"
            "  }, 900);\n"
            "}\n",

            "replace generic dashboard confirmation with a specific one",
        ),
    ]
    patch_file("dashboard.html", edits, marker="Added — after the refresh has had time to land, confirm with the")


def main():
    print(f"GeeTools Trader settings-confirmation patch — running in: {ROOT}\n")

    patch_telegram_notify_py()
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
    print("Every settings toggle (Style, Schedule, Market, Pause) now confirms")
    print("with its actual new value, on both Telegram and the dashboard.")


if __name__ == "__main__":
    main()
