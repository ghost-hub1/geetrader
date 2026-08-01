#!/usr/bin/env python3
"""
GeeTools Trader — Patch: Partial profit-taking at TP1
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder:

    python apply_patch_partial_tp.py

Your code already computed tp1 ("1R partial profit level") and tp2 ("2R
full profit level") — the intent was clearly there, but the actual exit
logic only ever closed the whole position at one blended target. This
finishes what the data structure already implied: the moment price
reaches TP1, the bot now closes roughly half the position for real,
locked-in profit, moves the stop to breakeven on the other half (same
buffer formula the existing full-trade breakeven already uses), and lets
the remainder actually chase TP2 instead of settling for an average.

Walked through every outcome before building this:
  - Price keeps running past TP1 to TP2: same or better total profit
    than before, nothing lost.
  - Price reverses after TP1: the trade now locks in real profit instead
    of potentially round-tripping back to breakeven or a loss on the
    whole position. This is the actual risk reduction, not just a
    profit-maximizing tweak.
  - Price never reaches TP1: completely unaffected, identical to today.

Configurable and can be turned off entirely:
    risk.partial_tp_enabled: true
    risk.partial_tp_fraction: 0.5

Win-rate/stats correctness: a trade's TRUE outcome (partial + final
combined) is what gets recorded and what counts toward win/loss and
consecutive-loss tracking — not just whatever happens to the remaining
half at final close. Verified this explicitly before shipping (see the
test suite run alongside this patch).

Every touched file is backed up first as <file>.bak_<timestamp>. Given
this changes trade-closing behavior, ALSO take a full snapshot of your
whole bot directory before applying, so restoring is one command:

    cp -r /opt/geetrader /opt/geetrader_backup_$(date +%Y%m%d_%H%M%S)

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
            "  # --- PARTIAL PROFIT-TAKING (added) ---------------------------------\n"
            "  # Close partial_tp_fraction of the position the instant price reaches\n"
            "  # TP1, move the stop to breakeven on the rest, let it chase TP2 for\n"
            "  # real instead of settling for a blended average target.\n"
            "  partial_tp_enabled: true\n"
            "  partial_tp_fraction: 0.5\n",

            "partial TP config",
        ),
    ]
    patch_file("config.yaml", edits, marker="PARTIAL PROFIT-TAKING (added)")


def patch_risk_py():
    edits = [
        # ── on_close: backward-compatible classification_pnl parameter ─────────
        (
            "    def on_close(self, pnl: float):\n"
            "        self.balance     += pnl\n"
            "        self.open_trades  = max(0, self.open_trades - 1)\n"
            "        if pnl < 0:\n"
            "            self.daily_loss         += abs(pnl)\n"
            "            self.consecutive_losses += 1\n"
            "            self.consecutive_wins    = 0\n"
            "            self.total_losses       += 1\n"
            "            # Added — mark when the block STARTS, so the cooldown timer has a\n"
            "            # reference point (only set once, the first time it's hit).\n"
            "            if self.consecutive_losses >= config.risk.max_consecutive_losses and not self.loss_block_started_at:\n"
            "                self.loss_block_started_at = datetime.now()\n"
            "        else:\n"
            "            self.daily_gain          += pnl\n"
            "            self.consecutive_wins   += 1\n"
            "            self.consecutive_losses  = 0\n"
            "            self.total_wins         += 1\n"
            "            self.loss_block_started_at = None  # added — clear on any win/breakeven\n"
            "            self.loss_block_reset_at   = None\n"
            "        self._persist_state()  # added by patch v3 — save daily counters immediately\n",

            "    def on_close(self, pnl: float, classification_pnl: float = None):\n"
            "        \"\"\"classification_pnl added — for a trade that had an earlier partial\n"
            "        close, `pnl` here is only the FINAL portion's P&L (the balance delta,\n"
            "        since the partial portion was already credited to balance separately),\n"
            "        but win/loss/consecutive-loss classification should reflect the trade's\n"
            "        TRUE total outcome. Existing callers passing only `pnl` are completely\n"
            "        unaffected — classification defaults to using `pnl` itself, exactly as\n"
            "        before this parameter existed.\"\"\"\n"
            "        _classify = classification_pnl if classification_pnl is not None else pnl\n"
            "        self.balance     += pnl\n"
            "        self.open_trades  = max(0, self.open_trades - 1)\n"
            "        if _classify < 0:\n"
            "            self.daily_loss         += abs(_classify)\n"
            "            self.consecutive_losses += 1\n"
            "            self.consecutive_wins    = 0\n"
            "            self.total_losses       += 1\n"
            "            # Added — mark when the block STARTS, so the cooldown timer has a\n"
            "            # reference point (only set once, the first time it's hit).\n"
            "            if self.consecutive_losses >= config.risk.max_consecutive_losses and not self.loss_block_started_at:\n"
            "                self.loss_block_started_at = datetime.now()\n"
            "        else:\n"
            "            self.daily_gain          += _classify\n"
            "            self.consecutive_wins   += 1\n"
            "            self.consecutive_losses  = 0\n"
            "            self.total_wins         += 1\n"
            "            self.loss_block_started_at = None  # added — clear on any win/breakeven\n"
            "            self.loss_block_reset_at   = None\n"
            "        self._persist_state()  # added by patch v3 — save daily counters immediately\n",

            "extend on_close with classification_pnl",
        ),
        # ── new methods: check_partial_tp / apply_partial_close ─────────────────
        (
            "    # ── Trailing stop update (call on every price update) ───────────────────\n"
            "    def update_trail(self, trade: Dict, current_price: float) -> Dict:\n",

            "    # ── Partial profit-taking (added) ────────────────────────────────────────\n"
            "    def check_partial_tp(self, trade: Dict, current_price: float) -> bool:\n"
            "        \"\"\"Added. True the moment price first reaches TP1, signaling the\n"
            "        caller to bank partial profit and move the stop to breakeven on the\n"
            "        remainder. Fires only once per trade.\"\"\"\n"
            "        if not getattr(config.risk, 'partial_tp_enabled', True):\n"
            "            return False\n"
            "        if trade.get(\"partial_closed\"):\n"
            "            return False\n"
            "        tp1 = trade.get(\"tp1\")\n"
            "        if tp1 is None:\n"
            "            return False\n"
            "        d = trade[\"direction\"]\n"
            "        if d == \"BUY\":\n"
            "            return current_price >= tp1\n"
            "        else:\n"
            "            return current_price <= tp1\n"
            "\n"
            "    def apply_partial_close(self, trade: Dict, current_price: float):\n"
            "        \"\"\"Added. Realizes partial P&L on partial_tp_fraction of the position,\n"
            "        reduces the tracked qty for the remainder, recomputes risk_usd for the\n"
            "        smaller remaining position, and moves the stop to breakeven (same\n"
            "        buffer formula as the existing full-trade breakeven logic) so the\n"
            "        remainder can't turn this trade into a net loss.\n"
            "        Returns (updated_trade, partial_qty_closed, partial_pnl_usd).\"\"\"\n"
            "        fraction = min(0.9, max(0.1, getattr(config.risk, 'partial_tp_fraction', 0.5)))\n"
            "        d      = trade[\"direction\"]\n"
            "        entry  = trade[\"entry\"]\n"
            "        full_qty = trade[\"qty\"]\n"
            "        partial_qty   = round(full_qty * fraction, 8)\n"
            "        remaining_qty = round(full_qty - partial_qty, 8)\n"
            "\n"
            "        pnl_pts     = (current_price - entry) if d == \"BUY\" else (entry - current_price)\n"
            "        partial_pnl = round(pnl_pts * partial_qty, 2)\n"
            "\n"
            "        trade[\"qty\"]                = remaining_qty\n"
            "        trade[\"partial_closed\"]     = True\n"
            "        trade[\"partial_pnl\"]        = partial_pnl\n"
            "        trade[\"partial_qty_closed\"] = partial_qty\n"
            "        trade[\"partial_exit_price\"] = current_price\n"
            "\n"
            "        # Move stop to breakeven on the remainder — same formula as the\n"
            "        # existing full-trade breakeven arming.\n"
            "        _be_buffer = trade[\"sl_dist\"] * _scalp('breakeven_buffer_mult', 0.10)\n"
            "        if d == \"BUY\":\n"
            "            new_sl = max(trade[\"sl\"], entry + _be_buffer)\n"
            "        else:\n"
            "            new_sl = min(trade[\"sl\"], entry - _be_buffer)\n"
            "        trade[\"sl\"] = new_sl\n"
            "        trade[\"breakeven_set\"] = True\n"
            "\n"
            "        # Recompute risk_usd for the smaller remaining position at its new\n"
            "        # (breakeven) stop, so dashboard/Telegram \"Risked $\" stays accurate.\n"
            "        new_sl_dist = abs(entry - trade[\"sl\"])\n"
            "        trade[\"risk_usd\"] = round(new_sl_dist * remaining_qty, 2)\n"
            "\n"
            "        log.runtime.info(\n"
            "            f\"[Risk] PARTIAL TP hit — closed {partial_qty} units @ {current_price:,.4f} \"\n"
            "            f\"(${partial_pnl:+.2f}), SL moved to breakeven {new_sl:,.4f} on remaining {remaining_qty} units\"\n"
            "        )\n"
            "        return trade, partial_qty, partial_pnl\n"
            "\n"
            "    # ── Trailing stop update (call on every price update) ───────────────────\n"
            "    def update_trail(self, trade: Dict, current_price: float) -> Dict:\n",

            "add check_partial_tp and apply_partial_close methods",
        ),
    ]
    patch_file("risk.py", edits, marker="Added. True the moment price first reaches TP1")


def patch_telegram_notify_py():
    edits = [
        (
            "def notify_trade_close(trade: dict, pnl: float, balance: float,\n",

            "def notify_partial_close(trade: dict, partial_pnl: float, partial_qty: float, balance: float):\n"
            "    \"\"\"Added. Sent the instant TP1 is hit and partial profit is banked.\"\"\"\n"
            "    symbol = trade.get('symbol_display', trade.get('symbol', '?'))\n"
            "    d      = trade.get('direction', '?')\n"
            "    pnl_str = f\"{'+' if partial_pnl >= 0 else ''}{partial_pnl:.2f}\"\n"
            "    msg = (\n"
            "        f\"🟡 <b>PARTIAL PROFIT TAKEN</b>\\n\"\n"
            "        f\"{DIVIDER}\\n\\n\"\n"
            "        f\"<b>{symbol}</b>  {d}\\n\\n\"\n"
            "        f\"<pre>\\n\"\n"
            "        f\"{'Qty closed':<12}{partial_qty:>10.4f}\\n\"\n"
            "        f\"{'Banked':<12}{pnl_str:>10}\\n\"\n"
            "        f\"</pre>\\n\"\n"
            "        f\"🛡️ Stop moved to breakeven on the remainder — it can no longer turn\\n\"\n"
            "        f\"this trade into a net loss.\\n\"\n"
            "        f\"🎯 Remainder now riding toward TP2\\n\"\n"
            "        f\"⚖️ Balance: <b>${balance:,.2f}</b>\\n\\n\"\n"
            "        f\"<i>{datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}</i>\"\n"
            "    )\n"
            "    send(msg, key=\"partial_close\", rate_limit=5)\n"
            "\n"
            "\n"
            "def notify_trade_close(trade: dict, pnl: float, balance: float,\n",

            "add notify_partial_close function",
        ),
    ]
    patch_file("telegram_notify.py", edits, marker="Added. Sent the instant TP1 is hit and partial profit is banked")


def patch_bot_py():
    edits = [
        # ── Insert partial-TP check right after trailing stop update ────────────
        (
            "                # Update trailing stop every tick\n"
            "                open_trade = risk_eng.update_trail(open_trade, price)\n"
            "\n"
            "                # ── OPPOSING SIGNAL / REVERSAL CHECK ─────────────────────────\n",

            "                # Update trailing stop every tick\n"
            "                open_trade = risk_eng.update_trail(open_trade, price)\n"
            "\n"
            "                # ── PARTIAL PROFIT-TAKING (added) ────────────────────────────\n"
            "                if risk_eng.check_partial_tp(open_trade, price):\n"
            "                    open_trade, _partial_qty, _partial_pnl = risk_eng.apply_partial_close(open_trade, price)\n"
            "                    risk_eng.balance += _partial_pnl  # realize partial profit into balance now\n"
            "                    _console.print(\n"
            "                        f\"\\n  [bold cyan][PARTIAL TP][/] {open_trade.get('symbol_display', open_trade['symbol'])} \"\n"
            "                        f\"banked ${_partial_pnl:+.2f} on {_partial_qty} units — SL now breakeven, remainder rides toward TP2\"\n"
            "                    )\n"
            "                    log.runtime.info(f\"PARTIAL TP: banked ${_partial_pnl:+.2f}, remainder {open_trade['qty']} units\")\n"
            "                    tg.notify_partial_close(open_trade, _partial_pnl, _partial_qty, risk_eng.balance)\n"
            "\n"
            "                # ── OPPOSING SIGNAL / REVERSAL CHECK ─────────────────────────\n",

            "insert partial-TP check after trailing stop update",
        ),
        # ── Final close: combine partial + final P&L for stats/record ───────────
        (
            "                if should_exit:\n"
            "                    d       = open_trade[\"direction\"]\n"
            "                    pnl_pts = (exit_price - open_trade[\"entry\"]) if d == \"BUY\" \\\n"
            "                              else (open_trade[\"entry\"] - exit_price)\n"
            "                    pnl_usd = round(pnl_pts * open_trade[\"qty\"], 2)\n"
            "                    risk_eng.on_close(pnl_usd)\n",

            "                if should_exit:\n"
            "                    d       = open_trade[\"direction\"]\n"
            "                    pnl_pts = (exit_price - open_trade[\"entry\"]) if d == \"BUY\" \\\n"
            "                              else (open_trade[\"entry\"] - exit_price)\n"
            "                    _final_portion_pnl = round(pnl_pts * open_trade[\"qty\"], 2)  # added — may be < full original qty\n"
            "                    _partial_pnl_earlier = open_trade.get(\"partial_pnl\", 0.0)   # added\n"
            "                    pnl_usd = round(_partial_pnl_earlier + _final_portion_pnl, 2)  # TRUE total outcome, added\n"
            "                    risk_eng.on_close(_final_portion_pnl, classification_pnl=pnl_usd)  # only credit final portion; classify by total\n",

            "combine partial + final P&L at full close",
        ),
    ]
    patch_file("bot.py", edits, marker="realize partial profit into balance now")


def main():
    print(f"GeeTools Trader partial-TP patch — running in: {ROOT}\n")

    patch_config_yaml()
    patch_risk_py()
    patch_telegram_notify_py()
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
    print("Partial profit-taking is now live — the bot will bank ~50% of a")
    print("position at TP1 and let the rest chase TP2 with a breakeven floor.")


if __name__ == "__main__":
    main()
