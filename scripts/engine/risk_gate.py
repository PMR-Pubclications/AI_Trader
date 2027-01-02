import time
from dataclasses import dataclass
from typing import Dict, Tuple
from .models import MarketTick, OrderIntent, OrderSide, Signal


class RiskGate:
    def __init__(self, policy: dict):
        self.policy = policy
        self.kill_switch_tripped = False
        self.kill_reason = ""
        self.daily_start_equity = 0.0
        self.current_equity = 0.0
        self.open_positions: Dict[str, float] = {}  # symbol -> notional USD
        self.last_trade_ts: Dict[str, float] = {}

    def sync_account(self, start_equity: float, current_equity: float, positions: Dict[str, float]):
        self.daily_start_equity = start_equity
        self.current_equity = current_equity
        self.open_positions = dict(positions)
        if start_equity > 0:
            drawdown_pct = ((start_equity - current_equity) / start_equity) * 100.0
            if drawdown_pct >= self.policy["max_daily_drawdown_pct"]:
                self.trip_kill_switch(f"Daily drawdown limit hit: {drawdown_pct:.2f}%")

    def trip_kill_switch(self, reason: str):
        self.kill_switch_tripped = True
        self.kill_reason = reason

    def evaluate(
        self,
        signal: Signal,
        tick: MarketTick,
        estimated_fee_slippage_bps: float,
    ) -> Tuple[bool, str, OrderIntent | None]:
        now = time.time()

        if self.kill_switch_tripped:
            return False, f"KILL_SWITCH_ACTIVE: {self.kill_reason}", None

        # 1. Stale data check
        tick_age = now - tick.event_time
        if tick_age > self.policy["max_tick_age_seconds"]:
            return False, f"STALE_TICK: age={tick_age:.2f}s", None

        # 2. Cost-aware net edge check
        net_edge = signal.expected_edge_bps - estimated_fee_slippage_bps
        if net_edge < self.policy["min_edge_after_fees_bps"]:
            return False, f"INSUFFICIENT_NET_EDGE: {net_edge:.1f} bps", None

        # 3. Cooldown check
        last_ts = self.last_trade_ts.get(signal.symbol, 0.0)
        if (now - last_ts) < self.policy["per_symbol_cooldown_seconds"]:
            return False, f"COOLDOWN_ACTIVE: {signal.symbol}", None

        # 4. Position & exposure caps
        notional = min(signal.target_notional_usd, self.policy["max_notional_per_order_usd"])
        current_total = sum(abs(v) for v in self.open_positions.values())
        if signal.side == OrderSide.BUY:
            if (signal.symbol not in self.open_positions) and (
                len(self.open_positions) >= self.policy["max_open_positions"]
            ):
                return False, "MAX_OPEN_POSITIONS_REACHED", None
            if (current_total + notional) > self.policy["max_total_exposure_usd"]:
                return False, f"MAX_EXPOSURE_EXCEEDED: {current_total + notional:.2f}", None

        limit_price = tick.bid if signal.side == OrderSide.BUY else tick.ask
        intent = OrderIntent(
            symbol=signal.symbol,
            side=signal.side,
            notional_usd=notional,
            limit_price=limit_price,
            model_version=signal.model_version,
        )
        return True, "APPROVED", intent

    def mark_executed(self, symbol: str):
        self.last_trade_ts[symbol] = time.time()

@dataclass(frozen=True)
class OSPressureSnapshot:
    handshake_ok: bool
    pressure_index: float          # Normalized 0.0–1.0 (thermal/load/backpressure)
    max_pressure_index: float = 0.85
    storage_free_gb: float = 30.0
    min_storage_free_gb: float = 5.0
