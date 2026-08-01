"""
GeeTools Trader v4.0 — Statistics Engine
Win rate, Sharpe, Sortino, Profit Factor, Drawdown, Streaks
"""
from typing import List, Dict
from datetime import datetime
import math
import config


def compute_stats_by_symbol(trades):
    """Added. Groups closed trades by symbol and computes win rate, P&L,
    and profit factor per symbol — so symbol-exclusion decisions can be
    made from real data instead of memory/anecdote."""
    from collections import defaultdict
    groups = defaultdict(list)
    for t in trades:
        sym = t.get('symbol_display', t.get('symbol', '?'))
        groups[sym].append(t)

    out = {}
    for sym, tlist in groups.items():
        wins   = [t for t in tlist if t.get('pnl', 0) > 0]
        losses = [t for t in tlist if t.get('pnl', 0) < 0]
        total_pnl  = sum(t.get('pnl', 0) for t in tlist)
        gross_win  = sum(t.get('pnl', 0) for t in wins)
        gross_loss = sum(abs(t.get('pnl', 0)) for t in losses)
        out[sym] = {
            'trades':      len(tlist),
            'wins':        len(wins),
            'losses':      len(losses),
            'win_rate':    round(len(wins) / len(tlist) * 100, 1) if tlist else 0,
            'total_pnl':   round(total_pnl, 2),
            'profit_factor': round(gross_win / max(gross_loss, 0.01), 2),
        }
    return out


def compute(trades: List[Dict], start_balance: float) -> Dict:  # fixed by fixup — was wrongly renamed
    if not trades:
        return _empty(start_balance)

    pnls     = [t["pnl"] for t in trades]
    wins     = [p for p in pnls if p > 0]
    losses   = [p for p in pnls if p <= 0]
    total_pl = sum(pnls)
    balance  = start_balance + total_pl

    win_rate    = len(wins) / len(pnls) * 100 if pnls else 0
    avg_win     = sum(wins)   / len(wins)   if wins   else 0
    avg_loss    = sum(losses) / len(losses) if losses else 0
    expectancy  = (win_rate/100 * avg_win) + ((1-win_rate/100) * avg_loss)

    gross_profit = sum(wins)
    gross_loss   = abs(sum(losses))
    profit_factor = gross_profit / gross_loss if gross_loss else float("inf")

    # Sharpe (daily returns approximation)
    sharpe  = _sharpe(pnls, start_balance)
    sortino = _sortino(pnls, start_balance)

    # Max drawdown
    max_dd, max_dd_pct = _drawdown(pnls, start_balance)

    # Streaks
    win_streak, loss_streak = _streaks(pnls)

    # Hold times
    hold_times = _hold_times(trades)
    avg_hold   = sum(hold_times) / len(hold_times) if hold_times else 0

    roi = (balance - start_balance) / start_balance * 100

    return {
        "total_trades":   len(trades),
        "wins":           len(wins),
        "losses":         len(losses),
        "win_rate":       round(win_rate, 1),
        "total_pl":       round(total_pl, 2),
        "balance":        round(balance, 2),
        "roi":            round(roi, 2),
        "avg_win":        round(avg_win, 2),
        "avg_loss":       round(avg_loss, 2),
        "expectancy":     round(expectancy, 2),
        "profit_factor":  round(profit_factor, 3) if profit_factor != float("inf") else 999,
        "sharpe":         round(sharpe, 3),
        "sortino":        round(sortino, 3),
        "max_drawdown":   round(max_dd, 2),
        "max_dd_pct":     round(max_dd_pct, 2),
        "best_trade":     round(max(pnls), 2),
        "worst_trade":    round(min(pnls), 2),
        "win_streak":     win_streak,
        "loss_streak":    loss_streak,
        "avg_hold_min":   round(avg_hold, 1),
        "gross_profit":   round(gross_profit, 2),
        "gross_loss":     round(gross_loss, 2),
    }


def _empty(balance: float) -> Dict:
    return {k: 0 for k in [
        "total_trades","wins","losses","win_rate","total_pl","roi",
        "avg_win","avg_loss","expectancy","profit_factor","sharpe","sortino",
        "max_drawdown","max_dd_pct","best_trade","worst_trade",
        "win_streak","loss_streak","avg_hold_min","gross_profit","gross_loss"
    ]} | {"balance": round(balance, 2)}


def _sharpe(pnls, start_balance, rf=0.0):
    if len(pnls) < 2:
        return 0.0
    returns = [p / start_balance * 100 for p in pnls]
    avg_r   = sum(returns) / len(returns)
    std_r   = math.sqrt(sum((r - avg_r)**2 for r in returns) / len(returns))
    return (avg_r - rf) / std_r if std_r else 0.0


def _sortino(pnls, start_balance, rf=0.0):
    if len(pnls) < 2:
        return 0.0
    returns   = [p / start_balance * 100 for p in pnls]
    avg_r     = sum(returns) / len(returns)
    neg       = [r for r in returns if r < 0]
    down_std  = math.sqrt(sum(r**2 for r in neg) / len(neg)) if neg else 0
    return (avg_r - rf) / down_std if down_std else 0.0


def _drawdown(pnls, start_balance):
    peak = start_balance
    bal  = start_balance
    max_dd = 0.0
    for p in pnls:
        bal += p
        if bal > peak:
            peak = bal
        dd = peak - bal
        if dd > max_dd:
            max_dd = dd
    max_dd_pct = max_dd / start_balance * 100 if start_balance else 0
    return max_dd, max_dd_pct


def _streaks(pnls):
    max_win = max_loss = cur_win = cur_loss = 0
    for p in pnls:
        if p > 0:
            cur_win  += 1; cur_loss = 0
        else:
            cur_loss += 1; cur_win  = 0
        max_win  = max(max_win,  cur_win)
        max_loss = max(max_loss, cur_loss)
    return max_win, max_loss


def _hold_times(trades):
    times = []
    for t in trades:
        try:
            o = datetime.fromisoformat(t["open_time"])
            c = datetime.fromisoformat(t["close_time"])
            times.append((c - o).total_seconds() / 60)
        except:
            pass
    return times


def equity_curve(trades: List[Dict], start_balance: float) -> List[Dict]:
    bal    = start_balance
    curve  = [{"time": "start", "balance": bal}]
    for t in trades:
        bal += t["pnl"]
        curve.append({
            "time":    t.get("close_time", "")[:16],
            "balance": round(bal, 2),
            "pnl":     t["pnl"],
        })
    return curve
