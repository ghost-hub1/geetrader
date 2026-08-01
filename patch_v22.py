#!/usr/bin/env python3
"""
GeeTools Trader — Patch v22: Real per-style entry timeframe + confidence
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Run this from your project folder, after patches v1-v21:

    python apply_patch_v22.py

v21 only changed EXIT management per style (stop distance, reward ratio,
hold time). This patch adds the two things that were actually missing —
confirmed feasible by checking that both Bybit and OANDA already support
the same interval-code convention ("5","15","60","240","D") the rest of
the codebase already uses, so no new broker plumbing was needed:

  1. Per-style TRIGGER TIMEFRAME — which candles actually generate the
     entry signal. Scalp reads 5-minute candles, Day Trade reads 15-minute,
     Swing reads 1-hour. Previously all three styles read the same 5m
     candles regardless of style.

  2. Per-style MTF CONTEXT TIMEFRAMES — the higher-timeframe confirmation
     check. Scalp confirms against 15M/1H, Day Trade against 1H/4H, Swing
     against 4H/Daily. Previously this was hardcoded to 1H/15M for every
     style, so a "swing" trade was being confirmed by the same short-term
     structure a scalp trade uses.

  3. Per-style MINIMUM CONFIDENCE — Scalp accepts setups from 60%
     confidence (casts a wider net, takes more trades, relies on volume of
     small edges), Day Trade requires 72%, Swing requires 82% (much more
     selective, since it's holding for up to 3 days on a wider stop).

How it works, mechanically: config.trading.interval and
config.trading.min_confidence are the two values the rest of the codebase
(bot.py's candle fetch, signals.py's BUY/SELL decision) already reads —
so instead of threading a new parameter through every function, switching
trading style now PROJECTS that style's settings onto those same two
config values, and onto a small new override in timeframes.py for the MTF
check. Everything downstream picks up the change automatically, with zero
changes needed to signals.py and no risk of missing a call site.

Deliberately NOT included here (see chat for why): MSB/CHOCH structure-
shift detection and 50/200 EMA alignment are real new indicators that
don't exist in this codebase at all — that's indicator development, not
reconfiguration, and it's a separate task. The chop/ADX veto also stays a
single global threshold for all styles in this pass.

Also fixes a genuine pre-existing crash bug found while testing this
patch (unrelated to trading style — signals.py has never been touched by
any previous patch): `threshold` was referenced by the RSI/Stochastic
exhaustion guard on lines that run BEFORE `threshold` was ever assigned.
Any time real market extremes actually triggered that guard (RSI > 80 or
< 20), signal computation would crash with UnboundLocalError. Fixed by
moving the assignment earlier in the function.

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


# ─────────────────────────────────────────────────────────────────────────
# 1. config.yaml — trigger/MTF/confidence per style
# ─────────────────────────────────────────────────────────────────────────
def patch_config_yaml():
    edits = [
        (
            "  trending_tp_use_midpoint: false  # was true — take TP1 instead of averaging toward TP2\n",

            "  trending_tp_use_midpoint: false  # was true — take TP1 instead of averaging toward TP2\n"
            "  # --- Entry timeframe/confidence (added by patch v22) -------------------\n"
            "  trigger_interval: \"5\"      # 5-minute — the signal-generating candle\n"
            "  min_confidence: 60         # lower bar — casts a wider net, more trades\n"
            "  mtf_setup_label: \"15M\"\n"
            "  mtf_setup_interval: \"15\"\n"
            "  mtf_macro_label: \"1H\"\n"
            "  mtf_macro_interval: \"60\"\n",

            "scalp trigger/MTF/confidence",
        ),
        (
            "  breakeven_buffer_mult: 0.10\n"
            "  trending_tp_use_midpoint: true\n"
            "  max_trade_hours: 8\n",

            "  breakeven_buffer_mult: 0.10\n"
            "  trending_tp_use_midpoint: true\n"
            "  max_trade_hours: 8\n"
            "  # --- Entry timeframe/confidence (added by patch v22) -------------------\n"
            "  trigger_interval: \"15\"     # 15-minute — the signal-generating candle\n"
            "  min_confidence: 72         # medium-high bar\n"
            "  mtf_setup_label: \"1H\"\n"
            "  mtf_setup_interval: \"60\"\n"
            "  mtf_macro_label: \"4H\"\n"
            "  mtf_macro_interval: \"240\"\n",

            "day_trade trigger/MTF/confidence",
        ),
        (
            "  breakeven_buffer_mult: 0.15\n"
            "  trending_tp_use_midpoint: true\n"
            "  max_trade_hours: 72\n",

            "  breakeven_buffer_mult: 0.15\n"
            "  trending_tp_use_midpoint: true\n"
            "  max_trade_hours: 72\n"
            "  # --- Entry timeframe/confidence (added by patch v22) -------------------\n"
            "  trigger_interval: \"60\"     # 1-hour — the signal-generating candle\n"
            "  min_confidence: 82         # very high bar — multi-day hold needs real conviction\n"
            "  mtf_setup_label: \"4H\"\n"
            "  mtf_setup_interval: \"240\"\n"
            "  mtf_macro_label: \"1D\"\n"
            "  mtf_macro_interval: \"D\"\n",

            "swing_trade trigger/MTF/confidence",
        ),
    ]
    patch_file("config.yaml", edits, marker="Entry timeframe/confidence (added by patch v22)")


# ─────────────────────────────────────────────────────────────────────────
# 2. timeframes.py — configurable MTF context timeframes
# ─────────────────────────────────────────────────────────────────────────
def patch_timeframes_py():
    edits = [
        (
            "# Broker interval mapping\n"
            "INTERVAL_MAP = {\n"
            "    \"1H\":  \"60\",\n"
            "    \"15M\": \"15\",\n"
            "    \"5M\":  \"5\",\n"
            "}\n",

            "# Broker interval mapping\n"
            "INTERVAL_MAP = {\n"
            "    \"1H\":  \"60\",\n"
            "    \"15M\": \"15\",\n"
            "    \"5M\":  \"5\",\n"
            "}\n"
            "\n"
            "# --- Configurable MTF context timeframes (added by patch v22) -----------\n"
            "# Previously hardcoded to 1H/15M for every trading style. RiskEngine.\n"
            "# set_trading_style() calls set_mtf_timeframes() to project the active\n"
            "# style's own context timeframes here.\n"
            "_MTF_MACRO_LABEL, _MTF_MACRO_CODE = \"1H\", \"60\"\n"
            "_MTF_SETUP_LABEL, _MTF_SETUP_CODE = \"15M\", \"15\"\n"
            "\n"
            "\n"
            "def set_mtf_timeframes(setup_label: str, setup_code: str, macro_label: str, macro_code: str):\n"
            "    \"\"\"Added by patch v22.\"\"\"\n"
            "    global _MTF_MACRO_LABEL, _MTF_MACRO_CODE, _MTF_SETUP_LABEL, _MTF_SETUP_CODE\n"
            "    _MTF_MACRO_LABEL, _MTF_MACRO_CODE = macro_label, macro_code\n"
            "    _MTF_SETUP_LABEL, _MTF_SETUP_CODE = setup_label, setup_code\n",

            "add configurable MTF timeframe state",
        ),
        (
            "    tf_configs = [\n"
            "        (\"1H\",  \"60\", 100),   # Macro trend direction\n"
            "        (\"15M\", \"15\", 100),   # Setup structure\n"
            "    ]\n",

            "    # Dynamic per-style timeframes, added by patch v22 (was hardcoded 1H/15M)\n"
            "    tf_configs = [\n"
            "        (_MTF_MACRO_LABEL, _MTF_MACRO_CODE, 100),   # Macro trend direction\n"
            "        (_MTF_SETUP_LABEL, _MTF_SETUP_CODE, 100),   # Setup structure\n"
            "    ]\n",

            "dynamic tf_configs in check_mtf_alignment",
        ),
        (
            "    weights = {\"1H\": 0.60, \"15M\": 0.40}\n",

            "    weights = {_MTF_MACRO_LABEL: 0.60, _MTF_SETUP_LABEL: 0.40}  # dynamic, added by patch v22\n",

            "dynamic weights dict",
        ),
        (
            "        if sig.interval == \"1H\":\n"
            "            bias_1h = sig.trend\n"
            "        elif sig.interval == \"15M\":\n"
            "            bias_15m = sig.trend\n",

            "        if sig.interval == _MTF_MACRO_LABEL:  # dynamic, added by patch v22\n"
            "            bias_1h = sig.trend\n"
            "        elif sig.interval == _MTF_SETUP_LABEL:\n"
            "            bias_15m = sig.trend\n",

            "dynamic bias tracking",
        ),
        (
            "    hard_conflict = False\n"
            "    one_hour = next((s for s in signals if s.interval == \"1H\"), None)\n"
            "    if one_hour:\n"
            "        if entry_direction == \"BUY\" and one_hour.trend == \"BEARISH\":\n"
            "            hard_conflict = True\n"
            "        elif entry_direction == \"SELL\" and one_hour.trend == \"BULLISH\":\n"
            "            hard_conflict = True\n",

            "    hard_conflict = False\n"
            "    one_hour = next((s for s in signals if s.interval == _MTF_MACRO_LABEL), None)  # dynamic, added by patch v22\n"
            "    if one_hour:\n"
            "        if entry_direction == \"BUY\" and one_hour.trend == \"BEARISH\":\n"
            "            hard_conflict = True\n"
            "        elif entry_direction == \"SELL\" and one_hour.trend == \"BULLISH\":\n"
            "            hard_conflict = True\n",

            "dynamic hard-conflict macro check",
        ),
        (
            "    if hard_conflict:\n"
            "        reason = f\"BLOCKED: 1H trend ({bias_1h}) directly opposes {entry_direction}. Never fight the higher TF.\"\n",

            "    if hard_conflict:\n"
            "        reason = f\"BLOCKED: {_MTF_MACRO_LABEL} trend ({bias_1h}) directly opposes {entry_direction}. Never fight the higher TF.\"\n",

            "dynamic block reason label",
        ),
    ]
    patch_file("timeframes.py", edits, marker="Configurable MTF context timeframes (added by patch v22)")


# ─────────────────────────────────────────────────────────────────────────
# 3. risk.py — project trigger/confidence/MTF when style is set/restored
# ─────────────────────────────────────────────────────────────────────────
def patch_risk_py():
    edits = [
        (
            "    def set_trading_style(self, style: str):\n"
            "        \"\"\"Added by patch v21. style: 'scalp' | 'day_trade' | 'swing_trade'.\"\"\"\n"
            "        if style not in (\"scalp\", \"day_trade\", \"swing_trade\"):\n"
            "            return\n"
            "        config.trading_style = style\n"
            "        self._persist_state()\n"
            "        log.runtime.info(f\"[Risk] Trading style set to {style} (manual)\")\n",

            "    def set_trading_style(self, style: str):\n"
            "        \"\"\"style: 'scalp' | 'day_trade' | 'swing_trade'.\n"
            "        Updated by patch v22 — now also projects the style's trigger\n"
            "        timeframe, MTF context timeframes, and minimum confidence onto the\n"
            "        actual global config keys bot.py/signals.py/timeframes.py already\n"
            "        read, so the whole signal pipeline reflects the active style, not\n"
            "        just exit management.\"\"\"\n"
            "        if style not in (\"scalp\", \"day_trade\", \"swing_trade\"):\n"
            "            return\n"
            "        config.trading_style = style\n"
            "        self._apply_style_projection(style)  # added by patch v22\n"
            "        self._persist_state()\n"
            "        log.runtime.info(f\"[Risk] Trading style set to {style} (manual)\")\n"
            "\n"
            "    def _apply_style_projection(self, style: str):\n"
            "        \"\"\"Added by patch v22. Pushes the style's trigger interval, MTF\n"
            "        context timeframes, and min confidence onto the real config values\n"
            "        the rest of the codebase reads — the actual mechanism that makes\n"
            "        each style genuinely trade differently, not just exit differently.\"\"\"\n"
            "        section = getattr(config, style, None)\n"
            "        if not section:\n"
            "            return\n"
            "        try:\n"
            "            trig = getattr(section, 'trigger_interval', None)\n"
            "            if trig is not None:\n"
            "                config.trading.interval = trig\n"
            "            conf = getattr(section, 'min_confidence', None)\n"
            "            if conf is not None:\n"
            "                config.trading.min_confidence = conf\n"
            "            import timeframes\n"
            "            timeframes.set_mtf_timeframes(\n"
            "                getattr(section, 'mtf_setup_label', '15M'),\n"
            "                getattr(section, 'mtf_setup_interval', '15'),\n"
            "                getattr(section, 'mtf_macro_label', '1H'),\n"
            "                getattr(section, 'mtf_macro_interval', '60'),\n"
            "            )\n"
            "            log.runtime.info(\n"
            "                f\"[Risk] Style projection: trigger={trig} min_conf={conf} \"\n"
            "                f\"mtf={getattr(section, 'mtf_setup_label', '?')}/{getattr(section, 'mtf_macro_label', '?')}\"\n"
            "            )\n"
            "        except Exception as e:\n"
            "            log.errors.error(f\"Failed to apply style projection for {style}: {e}\")\n",

            "set_trading_style projects timeframe/confidence/MTF",
        ),
        (
            "        elif _state.get(\"scalp_enabled\") is not None:\n"
            "            config.trading_style = \"scalp\" if _state[\"scalp_enabled\"] else \"day_trade\"\n"
            "        if _state.get(\"market_mode\") in (\"both\", \"crypto_only\", \"forex_only\"):\n"
            "            config.market_mode = _state[\"market_mode\"]\n",

            "        elif _state.get(\"scalp_enabled\") is not None:\n"
            "            config.trading_style = \"scalp\" if _state[\"scalp_enabled\"] else \"day_trade\"\n"
            "        if _state.get(\"market_mode\") in (\"both\", \"crypto_only\", \"forex_only\"):\n"
            "            config.market_mode = _state[\"market_mode\"]\n"
            "        # Added by patch v22 — apply the restored (or default) style's\n"
            "        # projection immediately at startup, not just when later cycled.\n"
            "        try:\n"
            "            self._apply_style_projection(getattr(config, 'trading_style', 'scalp'))\n"
            "        except Exception:\n"
            "            pass\n",

            "apply style projection at startup",
        ),
    ]
    patch_file("risk.py", edits, marker="Updated by patch v22 — now also projects the style's trigger")


def patch_signals_py():
    edits = [
        (
            "    # --- PATCH v4.1: RSI & STOCHASTIC EXHAUSTION GUARD ---\n"
            "    rsi_val = ind.get(\"rsi\", 50.0)\n"
            "    stoch_k = ind.get(\"stoch_k\", 50.0)\n"
            "\n"
            "    # Hard-block shorting extreme oversold bottoms\n"
            "    if sell_final >= buy_final and (rsi_val < 20.0 or stoch_k < 10.0):\n"
            "        log.signals.warning(f\"[{symbol}] SELL signal suppressed due to extreme oversold exhaustion (RSI: {rsi_val:.1f}, StochK: {stoch_k:.1f})\")\n"
            "        sell_final = min(sell_final, threshold - 1.0)\n"
            "\n"
            "    # Hard-block buying extreme overbought tops\n"
            "    elif buy_final > sell_final and (rsi_val > 80.0 or stoch_k > 90.0):\n"
            "        log.signals.warning(f\"[{symbol}] BUY signal suppressed due to extreme overbought exhaustion (RSI: {rsi_val:.1f}, StochK: {stoch_k:.1f})\")\n"
            "        buy_final = min(buy_final, threshold - 1.0)\n"
            "    # ----------------------------------------------------\n"
            "\n"
            "    threshold  = getattr(config.trading, \"min_confidence\", 62)\n"
            "    watch_line = threshold * 0.82\n",

            "    # Found and fixed by patch v22 — `threshold` was used below on lines that\n"
            "    # run BEFORE it was ever assigned. Any time the RSI/Stoch exhaustion guard\n"
            "    # actually fired (real market extremes — RSI>80 or <20), this crashed with\n"
            "    # UnboundLocalError. Moved the assignment up so the guard can use it.\n"
            "    threshold  = getattr(config.trading, \"min_confidence\", 62)\n"
            "    watch_line = threshold * 0.82\n"
            "\n"
            "    # --- PATCH v4.1: RSI & STOCHASTIC EXHAUSTION GUARD ---\n"
            "    rsi_val = ind.get(\"rsi\", 50.0)\n"
            "    stoch_k = ind.get(\"stoch_k\", 50.0)\n"
            "\n"
            "    # Hard-block shorting extreme oversold bottoms\n"
            "    if sell_final >= buy_final and (rsi_val < 20.0 or stoch_k < 10.0):\n"
            "        log.signals.warning(f\"[{symbol}] SELL signal suppressed due to extreme oversold exhaustion (RSI: {rsi_val:.1f}, StochK: {stoch_k:.1f})\")\n"
            "        sell_final = min(sell_final, threshold - 1.0)\n"
            "\n"
            "    # Hard-block buying extreme overbought tops\n"
            "    elif buy_final > sell_final and (rsi_val > 80.0 or stoch_k > 90.0):\n"
            "        log.signals.warning(f\"[{symbol}] BUY signal suppressed due to extreme overbought exhaustion (RSI: {rsi_val:.1f}, StochK: {stoch_k:.1f})\")\n"
            "        buy_final = min(buy_final, threshold - 1.0)\n"
            "    # ----------------------------------------------------\n",

            "fix threshold-used-before-defined crash",
        ),
    ]
    patch_file("signals.py", edits, marker="Found and fixed by patch v22 — `threshold` was used below")


def main():
    print(f"GeeTools Trader patch v22 — running in: {ROOT}\n")

    patch_config_yaml()
    patch_timeframes_py()
    patch_risk_py()
    patch_signals_py()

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
    print("Cycle Trading Style via /settings or the dashboard and watch the console —")
    print("you should see a '[Risk] Style projection: trigger=... min_conf=... mtf=...'")
    print("line confirming the whole pipeline actually switched, not just exits.")


if __name__ == "__main__":
    main()
