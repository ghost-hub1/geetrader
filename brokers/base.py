"""
GeeTools Trader v4.0 — Base Broker Adapter
All brokers implement this interface. The rest of the bot never
needs to know which broker it's talking to.
"""
from abc import ABC, abstractmethod
from typing import Optional, List, Dict
from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class MarketType(str, Enum):
    CRYPTO = "Crypto"
    FOREX  = "Forex"
    GOLD   = "Gold"
    INDEX  = "Index"


@dataclass
class Candle:
    time:   datetime
    open:   float
    high:   float
    low:    float
    close:  float
    volume: float


@dataclass
class Symbol:
    name:        str          # e.g. "EURUSD", "BTCUSDT"
    display:     str          # e.g. "EUR/USD", "BTC/USDT"
    market_type: MarketType
    pip_size:    float        # 0.0001 for forex, 1.0 for BTC
    broker:      str          # "bybit", "oanda", etc.


class BrokerAdapter(ABC):
    """Abstract base — every broker implements these methods."""

    @property
    @abstractmethod
    def name(self) -> str: ...

    @property
    @abstractmethod
    def market_type(self) -> MarketType: ...

    @abstractmethod
    def fetch_candles(self, symbol: str, interval: str, limit: int) -> Optional[List[Candle]]: ...

    @abstractmethod
    def fetch_price(self, symbol: str) -> Optional[float]: ...

    @abstractmethod
    def ping(self) -> bool: ...

    @abstractmethod
    def get_symbols(self) -> List[Symbol]: ...

    def health_dict(self) -> dict:
        return {"broker": self.name, "market": self.market_type.value}
