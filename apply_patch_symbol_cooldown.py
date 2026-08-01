#!/usr/bin/env python3
"""
GeeTools Trader — Patch: Per-symbol cooldown after a loss
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder:

    python apply_patch_symbol_cooldown.py

Two back-to-back incidents now (Gold, then ETH/USDT) showed the same
shape: identical entry, identical stop, re-entered within seconds of a
loss, stopped out again almost immediately. Whether that turns out to be
a genuine level retest or a data-pipeline issue, this rule protects
against it either way: after ANY symbol closes with a loss, that specific
symbol is blocked from opening a new trade for a configurable cooldown
window. Every other symbol keeps trading completely normally — this is
per-symbol, not a global pause.

Configurable, and can be turned off entirely:
    risk.symbol_cooldown_enabled: true
    risk.symbol_cooldown_minutes: 20

A win or breakeven on a symbol clears any cooldown for it immediately
(nothing to protect against after a good outcome). Cooldown state
persists across bot restarts, same as the other risk-state fields, so a
redeploy mid-cooldown doesn't quietly cancel the protection right when it
matters.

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


def patch_config_yaml():
    edits = [
        (
            "  risk_pct: 1.0\n",

            "  risk_pct: 1.0\n"
            "  # --- PER-SYMBOL COOLDOWN AFTER A LOSS (added) -----------------------\n"
            "  # Blocks new entries on a symbol for this long right after it takes a\n"
            "  # loss — protects against immediate re-entry at the same level.\n"
            "  symbol_cooldown_enabled: true\n"
            "  symbol_cooldown_minutes: 20\n",

            "symbol cooldown config",
        ),
    ]
    patch_file("config.yaml", edits, marker="PER-SYMBOL COOLDOWN AFTER A LOSS (added)")


def patch_risk_py():
    edits = [
        # ── init: new tracking dict ──────────────────────────────────────────────
        (
            "        self.loss_block_started_at = None  # added — when the block began\n"
            "        self.loss_block_reset_at   = None  # added — manually scheduled clear time, if any\n",

            "        self.loss_block_started_at = None  # added — when the block began\n"
            "        self.loss_block_reset_at   = None  # added — manually scheduled clear time, if any\n"
            "        self.symbol_cooldowns      = {}    # added — symbol -> cooldown expiry datetime\n",

            "init symbol_cooldowns dict",
        ),
        # ── persist ───────────────────────────────────────────────────────────────
        (
            "                \"daily_cap_notified\": self.daily_cap_notified,\n"
            "            })\n",

            "                \"daily_cap_notified\": self.daily_cap_notified,\n"
            "                \"symbol_cooldowns\": {  # added\n"
            "                    sym: dt.isoformat() for sym, dt in self.symbol_cooldowns.items()\n"
            "                },\n"
            "            })\n",

            "persist symbol_cooldowns",
        ),
        # ── restore on startup ────────────────────────────────────────────────────
        (
            "            if _state.get(\"daily_loss_reset_at\"):  # added\n"
            "                self.daily_loss_reset_at = datetime.fromisoformat(_state[\"daily_loss_reset_at\"])\n"
            "        except Exception:\n"
            "            pass\n",

            "            if _state.get(\"daily_loss_reset_at\"):  # added\n"
            "                self.daily_loss_reset_at = datetime.fromisoformat(_state[\"daily_loss_reset_at\"])\n"
            "            if _state.get(\"symbol_cooldowns\"):  # added\n"
            "                self.symbol_cooldowns = {\n"
            "                    sym: datetime.fromisoformat(dt_str)\n"
            "                    for sym, dt_str in _state[\"symbol_cooldowns\"].items()\n"
            "                }\n"
            "        except Exception:\n"
            "            pass\n",

            "restore symbol_cooldowns on startup",
        ),
        # ── new methods ───────────────────────────────────────────────────────────
        (
            "    def reset_consecutive_losses(self, when: str = \"now\"):\n",

            "    def record_symbol_result(self, symbol: str, pnl: float):\n"
            "        \"\"\"Added. After a LOSS, starts a cooldown for that specific symbol so\n"
            "        the bot can't immediately re-enter it at what may be the same level\n"
            "        within seconds/minutes of a stop-out. A win or breakeven clears any\n"
            "        existing cooldown for that symbol.\"\"\"\n"
            "        if not getattr(config.risk, 'symbol_cooldown_enabled', True):\n"
            "            return\n"
            "        if pnl < 0:\n"
            "            minutes = getattr(config.risk, 'symbol_cooldown_minutes', 20)\n"
            "            self.symbol_cooldowns[symbol] = datetime.now() + timedelta(minutes=minutes)\n"
            "            log.runtime.info(f\"[Risk] {symbol} cooldown started — no new entries for {minutes}m after this loss\")\n"
            "        else:\n"
            "            self.symbol_cooldowns.pop(symbol, None)\n"
            "        self._persist_state()\n"
            "\n"
            "    def is_symbol_cooling_down(self, symbol: str):\n"
            "        \"\"\"Added. Returns (True, reason) if `symbol` is still within its\n"
            "        post-loss cooldown window, else (False, \\\"\\\").\"\"\"\n"
            "        expiry = self.symbol_cooldowns.get(symbol)\n"
            "        if not expiry:\n"
            "            return False, \"\"\n"
            "        if datetime.now() >= expiry:\n"
            "            del self.symbol_cooldowns[symbol]\n"
            "            return False, \"\"\n"
            "        remaining_min = (expiry - datetime.now()).total_seconds() / 60\n"
            "        return True, f\"Cooldown active ({remaining_min:.0f}m remaining after recent loss)\"\n"
            "\n"
            "    def reset_consecutive_losses(self, when: str = \"now\"):\n",

            "add record_symbol_result and is_symbol_cooling_down methods",
        ),
    ]
    patch_file("risk.py", edits, marker="Added. After a LOSS, starts a cooldown for that specific symbol")


def patch_bot_py():
    edits = [
        # ── entry gate: check cooldown right after the schedule check ───────────
        (
            "                        _session = get_session()\n"
            "                        _can_trade_sched, _sched_reason = can_trade_now(sym_name)\n"
            "                        if not _can_trade_sched:\n"
            "                            _console.print(f\"  [dim]🕐 SKIP: {best.symbol.display} — {_sched_reason}[/]\")\n"
            "                            direction = None  # skip this scan\n",

            "                        _session = get_session()\n"
            "                        _can_trade_sched, _sched_reason = can_trade_now(sym_name)\n"
            "                        if not _can_trade_sched:\n"
            "                            _console.print(f\"  [dim]🕐 SKIP: {best.symbol.display} — {_sched_reason}[/]\")\n"
            "                            direction = None  # skip this scan\n"
            "\n"
            "                        # ── Per-symbol post-loss cooldown (added) ────────────\n"
            "                        if direction is not None:\n"
            "                            _cooling, _cooldown_reason = risk_eng.is_symbol_cooling_down(sym_name)\n"
            "                            if _cooling:\n"
            "                                _console.print(f\"  [dim]🧊 SKIP: {best.symbol.display} — {_cooldown_reason}[/]\")\n"
            "                                direction = None\n",

            "add symbol cooldown check at entry gate",
        ),
        # ── close handling: record the result for cooldown tracking ─────────────
        (
            "                    risk_eng.on_close(_final_portion_pnl, classification_pnl=pnl_usd)  # only credit final portion; classify by total\n",

            "                    risk_eng.on_close(_final_portion_pnl, classification_pnl=pnl_usd)  # only credit final portion; classify by total\n"
            "                    risk_eng.record_symbol_result(open_trade.get(\"symbol\", \"?\"), pnl_usd)  # added — cooldown tracking\n",

            "record symbol result for cooldown tracking",
        ),
    ]
    patch_file("bot.py", edits, marker="cooldown tracking")


def main():
    print(f"GeeTools Trader symbol-cooldown patch — running in: {ROOT}\n")

    patch_config_yaml()
    patch_risk_py()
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
    print("Any symbol that takes a loss now gets a 20-minute cooldown before the")
    print("bot will open a new trade on it again.")


if __name__ == "__main__":
    main()
