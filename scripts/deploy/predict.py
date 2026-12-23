from dataclasses import dataclass
from typing import Literal

Action = Literal["BUY", "SELL", "HOLD"]
RiskLevel = Literal["conservative", "moderate", "aggressive"]


@dataclass
class TradeProposal:
    symbol: str
    action: Action
    risk_tolerance: RiskLevel
    confidence: float
    size_fraction: float
    reason: str


def propose_trade(
    symbol: str,
    signal_score: float,
    volatility: float,
    risk_tolerance: RiskLevel = "moderate",
    max_position_pct: float = 0.05,
    min_signal_score: float = 0.25,
    volatility_penalty: float = 1.0,
) -> TradeProposal:
    abs_score = abs(signal_score)
    if volatility <= 0 or abs_score < min_signal_score:
        return TradeProposal(
            symbol=symbol,
            action="HOLD",
            risk_tolerance=risk_tolerance,
            confidence=round(min(abs_score, 1.0), 4),
            size_fraction=0.0,
            reason="below_threshold_or_invalid_vol",
        )

    action: Action = "BUY" if signal_score > 0 else "SELL"
    scaled = min(abs_score, 1.0) / (1.0 + (volatility * volatility_penalty))
    size = round(min(max_position_pct, max_position_pct * scaled), 4)
    return TradeProposal(
        symbol=symbol,
        action=action,
        risk_tolerance=risk_tolerance,
        confidence=round(min(abs_score, 1.0), 4),
        size_fraction=size,
        reason="model_signal",
    )
