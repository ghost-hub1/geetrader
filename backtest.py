"""
GeeTools Trader v4.0 — Backtesting Engine
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Just run:  python backtest.py
It will automatically test all symbols in your watchlist and
show you a combined results table at the end.

Optional CLI overrides (still work if you want them):
    python backtest.py --symbol BTCUSDT --days 90
    python backtest.py --all --days 60
    python backtest.py --symbol EUR_USD --days 180 --verbose
"""

import sys
import os
import time
import argparse
from datetime import datetime, timedelta
from typing import List, Dict, Optional
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(__file__))

import config
from indicators import compute_all
from signals import compute_signal, detect_regime, Signal
from risk import RiskEngine
from levels import detect_levels
from patterns import detect_patterns

# ── Colours ───────────────────────────────────────────────────────────────────
G   = "\033[92m"; R  = "\033[91m"; Y = "\033[93m"
C   = "\033[96m"; W  = "\033[97m"; D = "\033[2m"; RST = "\033[0m"
BOLD = "\033[1m"

# ── Default settings when run with no arguments ───────────────────────────────
DEFAULT_DAYS       = 90        # test 90 days of history
DEFAULT_BALANCE    = 10000.0   # starting balance in USD
DEFAULT_CONFIDENCE = 68.0      # minimum signal confidence to trade
DEFAULT_SYMBOLS    = config.watchlist   # uses whatever is in config.yaml

# Bybit-only symbols (OANDA requires API key so skip in auto mode)
CRYPTO_ONLY = [s for s in DEFAULT_SYMBOLS
               if not any(c in s for c in ["EUR","GBP","USD_","AUD","XAU","GBP_JPY"])]
if not CRYPTO_ONLY:
    CRYPTO_ONLY = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]


# ── Data fetching ─────────────────────────────────────────────────────────────

def _fetch_historical_bybit(symbol: str, interval: str, days: int) -> List[Dict]:
    import requests
    BASE    = "https://api.bybit.com"
    headers = {"User-Agent": "GeeTools-Backtest/3.0"}
    candles = []
    limit   = 200
    now_ms  = int(time.time() * 1000)
    start_ms       = now_ms - (days * 24 * 60 * 60 * 1000)
    current_end_ms = now_ms

    print(f"  {D}Fetching {symbol} {interval}m — {days} days...{RST}", end="", flush=True)

    while current_end_ms > start_ms:
        params = {
            "category": "spot", "symbol": symbol,
            "interval": interval, "limit": limit, "end": current_end_ms,
        }
        try:
            resp = requests.get(f"{BASE}/v5/market/kline",
                                params=params, headers=headers, timeout=15)
            data = resp.json()
            if data.get("retCode") != 0:
                print(f"\n  {R}API error: {data.get('retMsg')}{RST}")
                break
            batch = data["result"]["list"]
            if not batch:
                break
            for c in batch:
                ts = int(c[0])
                if ts < start_ms:
                    continue
                candles.append({
                    "time":   datetime.fromtimestamp(ts / 1000),
                    "open":   float(c[1]),
                    "high":   float(c[2]),
                    "low":    float(c[3]),
                    "close":  float(c[4]),
                    "volume": float(c[5]),
                })
            current_end_ms = int(batch[-1][0]) - 1
            if len(batch) < limit:
                break
            time.sleep(0.25)
        except Exception as e:
            print(f"\n  {R}Fetch error: {e}{RST}")
            break

    candles.sort(key=lambda c: c["time"])
    print(f" {G}{len(candles)} candles{RST}")
    return candles


# ── Core backtest logic ───────────────────────────────────────────────────────

@dataclass
class BacktestTrade:
    symbol: str
    direction: str
    entry_price: float
    exit_price: float
    pnl: float
    result: str
    entry_time: datetime
    exit_time: datetime
    confidence: float
    regime: str


@dataclass
class BacktestResult:
    symbol: str
    interval: str
    period_days: int
    start_date: datetime
    end_date: datetime
    initial_balance: float
    final_balance: float
    total_trades: int
    wins: int
    losses: int
    win_rate: float
    total_pnl: float
    total_roi: float
    max_drawdown_pct: float
    sharpe_ratio: float
    profit_factor: float
    avg_win: float
    avg_loss: float
    largest_win: float
    largest_loss: float
    expectancy: float
    verdict: str
    trades: List[BacktestTrade] = field(default_factory=list)
    equity_curve: List[float]   = field(default_factory=list)
    monthly_returns: Dict       = field(default_factory=dict)


def _compute_sharpe(equity_curve: List[float]) -> float:
    if len(equity_curve) < 2:
        return 0.0
    returns = [(equity_curve[i] - equity_curve[i-1]) / max(equity_curve[i-1], 0.01)
               for i in range(1, len(equity_curve))]
    if not returns:
        return 0.0
    avg = sum(returns) / len(returns)
    variance = sum((r - avg) ** 2 for r in returns) / max(len(returns) - 1, 1)
    std = variance ** 0.5 if variance > 0 else 1e-9
    return round(avg / max(std, 1e-9) * (252 ** 0.5), 3)


def _max_drawdown_pct(equity: List[float]) -> float:
    peak   = equity[0] if equity else 1
    max_dd = 0.0
    for val in equity:
        if val > peak:
            peak = val
        dd = (peak - val) / peak * 100
        if dd > max_dd:
            max_dd = dd
    return round(max_dd, 2)


def run_backtest(
    symbol: str,
    interval: str    = "5",
    days: int        = DEFAULT_DAYS,
    initial_balance: float = DEFAULT_BALANCE,
    min_confidence: float  = DEFAULT_CONFIDENCE,
    use_levels: bool   = True,
    use_patterns: bool = True,
    verbose: bool      = False,
) -> Optional[BacktestResult]:

    candles = _fetch_historical_bybit(symbol, interval, days)
    if len(candles) < 100:
        print(f"  {R}Not enough data for {symbol} — skipping{RST}")
        return None

    balance      = initial_balance
    equity_curve = [balance]
    open_trade   = None
    trades       = []
    warmup       = 50
    cfg          = config.risk

    for i in range(warmup, len(candles)):
        window  = candles[max(0, i - 100):i + 1]
        current = candles[i]
        price   = current["close"]

        # ── Manage open trade ─────────────────────────────────────────────────
        if open_trade:
            d      = open_trade["direction"]
            hit_tp = price >= open_trade["tp"] if d == "BUY" else price <= open_trade["tp"]
            hit_sl = price <= open_trade["sl"] if d == "BUY" else price >= open_trade["sl"]

            if hit_tp or hit_sl:
                exit_price = open_trade["tp"] if hit_tp else open_trade["sl"]
                pnl_pts    = (exit_price - open_trade["entry"]) if d == "BUY" \
                             else (open_trade["entry"] - exit_price)
                pnl_usd    = round(pnl_pts * open_trade["qty"], 4)
                balance   += pnl_usd
                equity_curve.append(balance)

                trades.append(BacktestTrade(
                    symbol=symbol, direction=d,
                    entry_price=open_trade["entry"], exit_price=exit_price,
                    pnl=pnl_usd, result="TP" if hit_tp else "SL",
                    entry_time=open_trade["entry_time"],
                    exit_time=current["time"],
                    confidence=open_trade["confidence"],
                    regime=open_trade["regime"],
                ))
                open_trade = None

                if verbose:
                    r_str = f"{G}WIN ✓{RST}" if hit_tp else f"{R}LOSS ✗{RST}"
                    print(f"    [{current['time'].strftime('%m-%d %H:%M')}] "
                          f"{r_str} {d} exit={exit_price:.4f} PnL ${pnl_usd:+.2f} Bal ${balance:,.2f}")
            continue

        # ── Look for entry ─────────────────────────────────────────────────────
        try:
            ind    = compute_all(window)
            regime = detect_regime(ind)
            sig    = compute_signal(ind, regime, symbol=symbol)
        except Exception:
            continue

        if sig["signal"] in (Signal.HOLD, Signal.WATCH):
            continue
        if sig["confidence"] < min_confidence:
            continue

        direction = sig["signal"].value

        # Level filter
        if use_levels:
            try:
                lctx = detect_levels(window, price)
                if direction == "BUY"  and lctx.is_near_resistance: continue
                if direction == "SELL" and lctx.is_near_support:    continue
            except Exception:
                pass

        # Pattern filter
        if use_patterns:
            try:
                pctx = detect_patterns(window)
                if direction == "BUY"  and pctx.net_bias == "BEARISH": continue
                if direction == "SELL" and pctx.net_bias == "BULLISH": continue
            except Exception:
                pass

        # Position sizing
        try:
            from indicators import atr as calc_atr
            atr_val  = calc_atr(window, 14)
            if atr_val == 0: continue
            sl_dist  = max(price * cfg.min_sl_pct / 100,
                           min(atr_val * 1.5, price * cfg.max_sl_pct / 100))
            tp_dist  = sl_dist * cfg.reward_ratio
            risk_usd = balance * (cfg.risk_pct / 100)
            qty      = round(risk_usd / sl_dist, 6)
            if qty <= 0: continue

            sl = price - sl_dist if direction == "BUY" else price + sl_dist
            tp = price + tp_dist if direction == "BUY" else price - tp_dist
        except Exception:
            continue

        open_trade = {
            "direction":  direction, "entry": price, "sl": sl, "tp": tp,
            "qty": qty, "risk_usd": round(risk_usd, 2),
            "entry_time": current["time"],
            "confidence": sig["confidence"],
            "regime": regime.value,
        }

    # ── Compile ───────────────────────────────────────────────────────────────
    wins   = [t for t in trades if t.pnl > 0]
    losses = [t for t in trades if t.pnl <= 0]
    total  = len(trades)

    if total == 0:
        print(f"  {Y}No trades generated for {symbol}{RST}")
        return None

    win_rate      = round(len(wins) / total * 100, 1)
    total_pnl     = round(sum(t.pnl for t in trades), 2)
    total_roi     = round((balance - initial_balance) / initial_balance * 100, 2)
    avg_win       = round(sum(t.pnl for t in wins)        / max(len(wins), 1), 2)
    avg_loss      = round(sum(abs(t.pnl) for t in losses) / max(len(losses), 1), 2)
    largest_win   = round(max((t.pnl for t in wins),   default=0), 2)
    largest_loss  = round(min((t.pnl for t in losses), default=0), 2)
    gross_win     = sum(t.pnl for t in wins)
    gross_loss    = sum(abs(t.pnl) for t in losses)
    profit_factor = round(gross_win / max(gross_loss, 0.01), 2)
    expectancy    = round(total_pnl / total, 2)
    max_dd_pct    = _max_drawdown_pct(equity_curve)
    sharpe        = _compute_sharpe(equity_curve)

    monthly = {}
    for t in trades:
        key = t.exit_time.strftime("%Y-%m")
        monthly[key] = round(monthly.get(key, 0) + t.pnl, 2)

    if total_pnl > 0 and profit_factor >= 1.2 and win_rate >= 50:
        verdict = "PROFITABLE"
    elif total_pnl > 0 and profit_factor >= 1.0:
        verdict = "MARGINAL"
    elif total < 15:
        verdict = "INSUFFICIENT DATA"
    else:
        verdict = "NOT PROFITABLE"

    return BacktestResult(
        symbol=symbol, interval=interval, period_days=days,
        start_date=candles[0]["time"], end_date=candles[-1]["time"],
        initial_balance=initial_balance, final_balance=round(balance, 2),
        total_trades=total, wins=len(wins), losses=len(losses),
        win_rate=win_rate, total_pnl=total_pnl, total_roi=total_roi,
        max_drawdown_pct=max_dd_pct, sharpe_ratio=sharpe,
        profit_factor=profit_factor, avg_win=avg_win, avg_loss=avg_loss,
        largest_win=largest_win, largest_loss=largest_loss,
        expectancy=expectancy, verdict=verdict,
        trades=trades, equity_curve=equity_curve, monthly_returns=monthly,
    )


# ── Results display ───────────────────────────────────────────────────────────

def _print_single(r: BacktestResult):
    pnl_c = G if r.total_pnl >= 0   else R
    wr_c  = G if r.win_rate  >= 50  else R
    pf_c  = G if r.profit_factor >= 1.0 else R
    sh_c  = G if r.sharpe_ratio  >= 0.5 else (Y if r.sharpe_ratio >= 0 else R)
    dd_c  = G if r.max_drawdown_pct <= 10 else (Y if r.max_drawdown_pct <= 20 else R)
    ec    = G if r.expectancy > 0 else R
    vc    = G if r.verdict == "PROFITABLE" else (Y if r.verdict == "MARGINAL" else R)

    print(f"\n{'═'*58}")
    print(f"  {BOLD}{W}{r.symbol}  {r.interval}m  |  {r.period_days} days{RST}")
    print(f"  {D}{r.start_date.strftime('%Y-%m-%d')} → {r.end_date.strftime('%Y-%m-%d')}{RST}")
    print(f"{'─'*58}")
    print(f"  {'Balance:':<26} ${r.initial_balance:>9,.2f} → {pnl_c}${r.final_balance:>10,.2f}{RST}")
    print(f"  {'Total P&L:':<26} {pnl_c}${r.total_pnl:>+9,.2f}  ({r.total_roi:+.1f}%){RST}")
    print(f"  {'Trades:':<26} {r.total_trades:>10}  ({G}{r.wins}W{RST}/{R}{r.losses}L{RST})")
    print(f"  {'Win Rate:':<26} {wr_c}{r.win_rate:>9.1f}%{RST}")
    print(f"  {'Profit Factor:':<26} {pf_c}{r.profit_factor:>10.2f}{RST}  (>1.0 = good)")
    print(f"  {'Expectancy/trade:':<26} {ec}${r.expectancy:>+9.2f}{RST}")
    print(f"  {'Sharpe Ratio:':<26} {sh_c}{r.sharpe_ratio:>10.3f}{RST}  (>0.5 = good)")
    print(f"  {'Max Drawdown:':<26} {dd_c}{r.max_drawdown_pct:>9.1f}%{RST}")
    print(f"  {'Avg Win / Avg Loss:':<26} {G}${r.avg_win:.2f}{RST} / {R}${r.avg_loss:.2f}{RST}")
    print(f"  {'Largest Win / Loss:':<26} {G}${r.largest_win:.2f}{RST} / {R}${r.largest_loss:.2f}{RST}")

    if r.monthly_returns:
        print(f"\n  Monthly Returns:")
        for month, pnl in sorted(r.monthly_returns.items()):
            bar   = "█" * min(18, max(1, int(abs(pnl) / 30)))
            color = G if pnl >= 0 else R
            print(f"    {month}  {color}{pnl:>+8.2f}  {bar}{RST}")

    print(f"\n  Verdict: [{vc}]{BOLD}{r.verdict}{RST}]")
    print(f"{'═'*58}\n")


def _print_summary_table(results: List[BacktestResult]):
    print(f"\n{'═'*78}")
    print(f"  {BOLD}{W}BACKTEST SUMMARY — ALL SYMBOLS{RST}")
    print(f"{'─'*78}")
    hdr = f"  {'Symbol':<12} {'Trades':>6} {'WR%':>6} {'PF':>6} {'PnL':>10} {'ROI':>7} {'MaxDD':>7} {'Verdict':<18}"
    print(f"{W}{hdr}{RST}")
    print(f"{'─'*78}")

    for r in results:
        vc = G if r.verdict == "PROFITABLE" else (Y if r.verdict == "MARGINAL" else R)
        pc = G if r.total_pnl >= 0 else R
        wc = G if r.win_rate >= 50 else R
        fc = G if r.profit_factor >= 1.0 else R
        dc = G if r.max_drawdown_pct <= 15 else R

        print(
            f"  {W}{r.symbol:<12}{RST}"
            f" {r.total_trades:>6}"
            f" {wc}{r.win_rate:>5.1f}%{RST}"
            f" {fc}{r.profit_factor:>6.2f}{RST}"
            f" {pc}{r.total_pnl:>+10.2f}{RST}"
            f" {pc}{r.total_roi:>+6.1f}%{RST}"
            f" {dc}{r.max_drawdown_pct:>6.1f}%{RST}"
            f"  {vc}{r.verdict}{RST}"
        )

    print(f"{'─'*78}")
    profitable = [r for r in results if r.verdict == "PROFITABLE"]
    marginal   = [r for r in results if r.verdict == "MARGINAL"]
    losing     = [r for r in results if r.verdict == "NOT PROFITABLE"]

    if profitable:
        print(f"  {G}✓ Profitable ({len(profitable)}): {', '.join(r.symbol for r in profitable)}{RST}")
    if marginal:
        print(f"  {Y}~ Marginal   ({len(marginal)}): {', '.join(r.symbol for r in marginal)}{RST}")
    if losing:
        print(f"  {R}✗ Losing     ({len(losing)}): {', '.join(r.symbol for r in losing)}{RST}")

    print(f"\n  {'Recommendation:'}")
    if profitable:
        best = max(profitable, key=lambda r: r.profit_factor)
        print(f"  {G}Run paper trading on: {best.symbol} (best profit factor: {best.profit_factor}){RST}")
        if len(profitable) > 1:
            others = [r.symbol for r in profitable if r.symbol != best.symbol]
            print(f"  {G}Also solid: {', '.join(others)}{RST}")
    elif marginal:
        print(f"  {Y}Raise min_confidence in config.yaml to 72-75 and re-run{RST}")
    else:
        print(f"  {R}Strategy needs work — do not use on live money{RST}")
    print(f"{'═'*78}\n")


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="GeeTools Backtest Engine v4.0",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--symbol",     default=None,  help="Single symbol (default: all watchlist)")
    parser.add_argument("--all",        action="store_true", help="Test all watchlist symbols")
    parser.add_argument("--days",       type=int,   default=DEFAULT_DAYS)
    parser.add_argument("--balance",    type=float, default=DEFAULT_BALANCE)
    parser.add_argument("--confidence", type=float, default=DEFAULT_CONFIDENCE)
    parser.add_argument("--interval",   default="5")
    parser.add_argument("--no-levels",   action="store_true")
    parser.add_argument("--no-patterns", action="store_true")
    parser.add_argument("--verbose",    action="store_true")
    args = parser.parse_args()

    print(f"\n{C}{'━'*58}{RST}")
    print(f"{C}  {BOLD}GeeTools Trader v4.0 — Backtest Engine{RST}")
    print(f"{C}{'━'*58}{RST}")

    # Auto mode (no arguments given) — test all crypto symbols
    if not args.symbol and not args.all:
        symbols = CRYPTO_ONLY
        print(f"  {W}Mode:{RST}     Auto — testing all {len(symbols)} crypto symbols")
        print(f"  {W}Period:{RST}   {DEFAULT_DAYS} days")
        print(f"  {W}Balance:{RST}  ${DEFAULT_BALANCE:,.2f}")
        print(f"  {W}Symbols:{RST}  {', '.join(symbols)}")
        print(f"  {D}(tip: python backtest.py --symbol BTCUSDT --days 180 for custom run){RST}")
        print(f"{C}{'━'*58}{RST}\n")

    elif args.symbol:
        symbols = [args.symbol.upper()]
        print(f"  {W}Mode:{RST}     Single symbol")
        print(f"  {W}Symbol:{RST}   {args.symbol}")
        print(f"  {W}Period:{RST}   {args.days} days")
        print(f"{C}{'━'*58}{RST}\n")
    else:
        symbols = DEFAULT_SYMBOLS
        print(f"  {W}Mode:{RST}     All watchlist symbols ({len(symbols)})")
        print(f"  {W}Period:{RST}   {args.days} days")
        print(f"{C}{'━'*58}{RST}\n")

    days       = args.days
    balance    = args.balance
    confidence = args.confidence

    results = []
    for sym in symbols:
        print(f"{C}  Testing {sym}...{RST}")
        r = run_backtest(
            symbol=sym, interval=args.interval,
            days=days, initial_balance=balance,
            min_confidence=confidence,
            use_levels=not args.no_levels,
            use_patterns=not args.no_patterns,
            verbose=args.verbose,
        )
        if r:
            _print_single(r)
            results.append(r)

    if len(results) > 1:
        _print_summary_table(results)
    elif not results:
        print(f"\n  {R}No results generated. Check your internet connection.{RST}\n")


if __name__ == "__main__":
    main()
