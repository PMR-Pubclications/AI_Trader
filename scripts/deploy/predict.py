from dataclasses import dataclass
from typing import Literal

Action = Literal["BUY", "SELL", "HOLD"]


@dataclass
class TradeProposal:
    symbol: str
    action: Action
    confidence: float
    size_fraction: float
    reason: str


def propose_trade(
    symbol: str,
    signal_score: float,
    volatility: float,
    max_position_pct: float = 0.05,
) -> TradeProposal:
    if volatility <= 0 or abs(signal_score) < 0.25:
        return TradeProposal(symbol, "HOLD", abs(signal_score), 0.0, "below_threshold")

    action: Action = "BUY" if signal_score > 0 else "SELL"
    scaled = min(abs(signal_score), 1.0) / (1.0 + volatility)
    size = round(min(max_position_pct, max_position_pct * scaled), 4)
    return TradeProposal(symbol, action, round(min(abs(signal_score), 1.0), 4), size, "model_signal")
