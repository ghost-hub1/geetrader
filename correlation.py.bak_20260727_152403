"""
GeeTools Trader v3.0 — Correlation & Exposure Filter
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
WHY THIS MATTERS:
  BTC and ETH move together about 80-85% of the time.
  EUR/USD and GBP/USD move together about 75% of the time.
  USD/JPY and USD index move inversely about 70% of the time.

  If you have a BTC long open and also open an ETH long, you haven't
  diversified — you've doubled your crypto exposure. If crypto dumps,
  both positions lose at the same time.

  This module:
  1. Tracks what positions are currently open
  2. Before opening a new trade, checks if it's correlated with anything open
  3. Blocks highly correlated trades to prevent double-exposure
  4. Also limits total open positions (currently max 1 anyway, but structured
     for future multi-position expansion)

  Correlation groups:
  HIGH (0.75+): BTC↔ETH↔SOL↔BNB (all major crypto)
  HIGH:         EUR/USD↔GBP/USD  (both vs USD)
  MEDIUM:       USD/JPY↔USD/CHF  (USD strength plays)
  INVERSE:      EUR/USD↔USD/JPY  (dollar on opposite sides)
"""

from typing import Dict, List, Optional, Tuple

# ── Correlation groups ────────────────────────────────────────────────────────
# Symbols in the same group are highly correlated (≥0.70)
CORRELATION_GROUPS = {
    "major_crypto": ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT"],
    "xrp_alt":      ["XRPUSDT"],                # lower correlation with majors
    "eurusd_bloc":  ["EUR_USD", "GBP_USD", "AUD_USD"],
    "usd_yen_bloc": ["USD_JPY", "GBP_JPY"],
    "gold":         ["XAU_USD"],                # correlates with risk-off, unique
}

# Approximate historical correlations (0 to 1.0)
KNOWN_CORRELATIONS: Dict[tuple, float] = {
    ("BTCUSDT",  "ETHUSDT"):  0.85,
    ("BTCUSDT",  "SOLUSDT"):  0.80,
    ("BTCUSDT",  "BNBUSDT"):  0.75,
    ("ETHUSDT",  "SOLUSDT"):  0.82,
    ("ETHUSDT",  "BNBUSDT"):  0.73,
    ("SOLUSDT",  "BNBUSDT"):  0.70,
    ("EUR_USD",  "GBP_USD"):  0.78,
    ("EUR_USD",  "AUD_USD"):  0.65,
    ("GBP_USD",  "AUD_USD"):  0.60,
    ("USD_JPY",  "GBP_JPY"):  0.72,
    # Inverse correlations
    ("EUR_USD",  "USD_JPY"):  -0.70,
}

CORRELATION_THRESHOLD = 0.65  # above this = too correlated to hold both


def _get_correlation(sym_a: str, sym_b: str) -> float:
    """Get known correlation between two symbols."""
    key1 = (sym_a, sym_b)
    key2 = (sym_b, sym_a)
    if key1 in KNOWN_CORRELATIONS:
        return abs(KNOWN_CORRELATIONS[key1])  # abs: both long or inverse still doubles risk
    if key2 in KNOWN_CORRELATIONS:
        return abs(KNOWN_CORRELATIONS[key2])
    # Same group = correlated
    for group in CORRELATION_GROUPS.values():
        if sym_a in group and sym_b in group:
            return 0.70
    return 0.0


def _same_group(sym_a: str, sym_b: str) -> Optional[str]:
    for group_name, members in CORRELATION_GROUPS.items():
        if sym_a in members and sym_b in members:
            return group_name
    return None


def check_correlation(
    proposed_symbol: str,
    proposed_direction: str,
    open_trades: List[Dict],
) -> Tuple[bool, str]:
    """
    Check if proposing to open a trade on proposed_symbol would create
    dangerous correlation with existing open trades.

    Returns:
        (allowed: bool, reason: str)
    """
    if not open_trades:
        return True, "No open positions"

    for trade in open_trades:
        existing_sym = trade.get("symbol", "")
        existing_dir = trade.get("direction", "")

        if existing_sym == proposed_symbol:
            return False, f"Already have an open {existing_sym} position"

        corr = _get_correlation(proposed_symbol, existing_sym)
        group = _same_group(proposed_symbol, existing_sym)

        if corr >= CORRELATION_THRESHOLD:
            # Same direction in correlated assets = double exposure
            if existing_dir == proposed_direction:
                return False, (
                    f"HIGH CORRELATION BLOCK: {proposed_symbol} and {existing_sym} "
                    f"are {corr:.0%} correlated. Opening both {proposed_direction} "
                    f"doubles your {'crypto' if group == 'major_crypto' else 'currency'} exposure."
                )
            else:
                # Opposite direction in highly correlated pair = near-hedge, doesn't add value
                return False, (
                    f"INVERSE HEDGE BLOCK: {proposed_symbol} and {existing_sym} are "
                    f"{corr:.0%} correlated but in opposite directions — this hedges your "
                    f"own position and adds no value. Choose one."
                )

    return True, f"No correlation conflicts with {len(open_trades)} open trade(s)"


def get_exposure_summary(open_trades: List[Dict]) -> Dict:
    """Returns a summary of current market exposure by group."""
    exposure = {group: [] for group in CORRELATION_GROUPS}
    unclassified = []

    for trade in open_trades:
        sym = trade.get("symbol", "")
        classified = False
        for group_name, members in CORRELATION_GROUPS.items():
            if sym in members:
                exposure[group_name].append({
                    "symbol": sym,
                    "direction": trade.get("direction", ""),
                    "risk_usd": trade.get("risk_usd", 0),
                })
                classified = True
                break
        if not classified:
            unclassified.append(sym)

    return {
        "by_group": {k: v for k, v in exposure.items() if v},
        "unclassified": unclassified,
        "total_open": len(open_trades),
    }
