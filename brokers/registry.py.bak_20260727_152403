"""
GeeTools Trader v1.5 — Broker Registry
Manages all active brokers and runs the unified multi-market scan.
"""
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass

from brokers.base import BrokerAdapter, Candle, Symbol, MarketType
from brokers.bybit import BybitAdapter
from brokers.oanda import OANDAAdapter
import logger as log


@dataclass
class ScanResult:
    symbol:     Symbol
    price:      float
    candles:    List[Candle]
    confidence: float
    signal:     str     # "BUY", "SELL", "HOLD"
    regime:     str
    indicators: dict
    broker:     str
    market:     str


class BrokerRegistry:
    """
    Holds all configured broker adapters.
    Provides a unified scan across all markets.
    """

    def __init__(self):
        self._brokers: Dict[str, BrokerAdapter] = {}
        self._setup()

    def _setup(self):
        # Always add Bybit (crypto)
        self._brokers["bybit"] = BybitAdapter()
        log.runtime.info("Broker registered: Bybit (Crypto)")

        # Add OANDA only if configured
        try:
            oanda = OANDAAdapter()
            if oanda.is_configured():
                self._brokers["oanda"] = oanda
                log.runtime.info("Broker registered: OANDA (Forex)")
            else:
                log.runtime.info("OANDA not configured — crypto only. See brokers/oanda.py for setup.")
        except Exception as e:
            log.errors.warning(f"OANDA init failed: {e}")

    def get_broker(self, name: str) -> Optional[BrokerAdapter]:
        return self._brokers.get(name)

    def all_brokers(self) -> List[BrokerAdapter]:
        return list(self._brokers.values())

    def all_symbols(self) -> List[Tuple[BrokerAdapter, Symbol]]:
        """Returns (broker, symbol) pairs for every active symbol."""
        pairs = []
        for broker in self._brokers.values():
            for sym in broker.get_symbols():
                pairs.append((broker, sym))
        return pairs

    def fetch_candles(self, broker_name: str, symbol: str,
                      interval: str = "5", limit: int = 100) -> Optional[List[Candle]]:
        broker = self.get_broker(broker_name)
        if not broker:
            return None
        return broker.fetch_candles(symbol, interval, limit)

    def fetch_price(self, broker_name: str, symbol: str) -> Optional[float]:
        broker = self.get_broker(broker_name)
        if not broker:
            return None
        return broker.fetch_price(symbol)

    def health_all(self) -> List[dict]:
        return [b.health_dict() for b in self._brokers.values()]

    def ping_all(self):
        for broker in self._brokers.values():
            ok = broker.ping()
            status = "OK" if ok else "UNREACHABLE"
            log.runtime.info(f"Ping [{broker.name}]: {status}")
