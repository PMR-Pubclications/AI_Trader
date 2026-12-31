from dataclasses import dataclass
import numpy as np
import pandas as pd

def compute_atr(ohlcv: list[list[float]], period: int = 14) -> float:
    """ohlcv rows: [timestamp, open, high, low, close, volume]."""
    df = pd.DataFrame(ohlcv, columns=["ts", "open", "high", "low", "close", "volume"])
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr = tr.ewm(alpha=1 / period, adjust=False).mean().iloc[-1]
    return float(atr)

@dataclass(frozen=True)
class SizingResult:
    amount: float
    stop_price: float
    risk_usdt: float

def size_by_atr(
    equity_usdt: float,
    entry_price: float,
    atr: float,
    side: str,
    risk_per_trade: float = 0.01,     # 1% of equity
    atr_multiple: float = 2.0,
    max_notional_pct: float = 0.25,   # cap single-trade exposure at 25% of equity
) -> SizingResult:
    if atr <= 0 or entry_price <= 0:
        raise ValueError("ATR and entry_price must be positive")

    stop_distance = atr_multiple * atr
    risk_usdt = equity_usdt * risk_per_trade
    raw_amount = risk_usdt / stop_distance

    # Enforce notional cap
    max_amount = (equity_usdt * max_notional_pct) / entry_price
    amount = min(raw_amount, max_amount)

    stop_price = (
        entry_price - stop_distance if side == "buy" else entry_price + stop_distance
    )
    return SizingResult(amount=amount, stop_price=stop_price, risk_usdt=risk_usdt)
