from dataclasses import dataclass
from typing import Literal

@dataclass(frozen=True)
class TradeSignal:
    symbol: str
    action: Literal["BUY", "SELL", "HOLD"]
    confidence: float          # 0.0 to 1.0
    stop_loss_pct: float       # e.g., 0.02 for 2%
    rationale: str
