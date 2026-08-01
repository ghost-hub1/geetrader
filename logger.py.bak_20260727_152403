"""Logging setup for GeeTools Trader v1.5"""
import logging
import os
from logging.handlers import RotatingFileHandler

LOG_DIR = os.path.join(os.path.dirname(__file__), "logs")
os.makedirs(LOG_DIR, exist_ok=True)

FMT = "%(asctime)s | %(levelname)-8s | %(name)-12s | %(message)s"
DATE = "%Y-%m-%d %H:%M:%S"

def _make(name: str, filename: str, level=logging.DEBUG,
           maxBytes: int = 5_000_000, backupCount: int = 3) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(level)
    if logger.handlers:
        return logger
    fh = RotatingFileHandler(
        os.path.join(LOG_DIR, filename),
        maxBytes=maxBytes, backupCount=backupCount, encoding="utf-8"
    )
    fh.setFormatter(logging.Formatter(FMT, DATE))
    fh.setLevel(level)
    logger.addHandler(fh)
    return logger

runtime = _make("runtime",  "runtime.log")
errors  = _make("errors",   "errors.log",  logging.WARNING)
api_log = _make("api",      "api.log")
# signals.log is the chattiest logger (every scan tick) — tighter cap
# (added by patch v3). data/*.json + data/*.csv are the durable, valuable
# record and are never rotated/pruned; only these plain-text diagnostic
# logs are capped, since they're superseded by the structured trade data.
signals = _make("signals",  "signals.log", maxBytes=1_500_000, backupCount=2)
trades  = _make("trades",   "trades.log")

# Console handler for runtime only
_ch = logging.StreamHandler()
_ch.setFormatter(logging.Formatter(FMT, DATE))
_ch.setLevel(logging.INFO)
runtime.addHandler(_ch)
