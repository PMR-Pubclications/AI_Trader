from dataclasses import dataclass, field
from enum import Enum
import time
import uuid


class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(str, Enum):
    PENDING = "PENDING"
    REJECTED = "REJECTED"
    SHADOW_FILLED = "SHADOW_FILLED"
    SUBMITTED = "SUBMITTED"
    FILLED = "FILLED"
    CANCELED = "CANCELED"


@dataclass(frozen=True)
class MarketTick:
    symbol: str
    bid: float
    ask: float
    event_time: float  # Unix epoch (exchange/source time, not arrival time)


@dataclass(frozen=True)
class Signal:
    symbol: str
    side: OrderSide
    confidence: float          # 0.0 to 1.0
    expected_edge_bps: float   # Gross expected edge before fees/slippage
    target_notional_usd: float
    model_version: str
    created_at: float = field(default_factory=time.time)


@dataclass
class OrderIntent:
    symbol: str
    side: OrderSide
    notional_usd: float
    limit_price: float
    model_version: str
    client_order_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: OrderStatus = OrderStatus.PENDING
    reason: str = ""
