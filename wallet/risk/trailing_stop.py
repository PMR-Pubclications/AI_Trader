from dataclasses import dataclass
from typing import Literal

@dataclass
class TrailingStopState:
    side: Literal["long", "short"]
    entry_price: float
    stop_price: float
    extreme_price: float          # highest high (long) or lowest low (short)
    activated: bool = False

class TrailingStopManager:
    def __init__(
        self,
        *,
        trail_distance: float | None = None,   # e.g. 2.0 * ATR (absolute price units)
        trail_pct: float | None = None,        # e.g. 0.025 (2.5%) if not using ATR
        activation_pct: float = 0.0,           # e.g. 0.015 -> start trailing after +1.5%
        min_update_pct: float = 0.002,         # only push exchange order if stop moves >= 0.2%
    ):
        if (trail_distance is None) == (trail_pct is None):
            raise ValueError("Provide exactly one of trail_distance or trail_pct")
        self.trail_distance = trail_distance
        self.trail_pct = trail_pct
        self.activation_pct = activation_pct
        self.min_update_pct = min_update_pct

    def _distance(self, ref_price: float) -> float:
        return self.trail_distance if self.trail_distance is not None else ref_price * self.trail_pct

    def update(self, state: TrailingStopState, bar_high: float, bar_low: float, last_price: float) -> tuple[bool, bool]:
        """
        Returns (should_exit, stop_order_needs_replace).
        Checks stop trigger BEFORE ratcheting on the current bar to avoid optimistic fills.
        """
        # 1. Check if current bar already hit the existing stop
        if state.side == "long":
            if bar_low <= state.stop_price:
                return True, False
            state.extreme_price = max(state.extreme_price, bar_high)
            gain_pct = (state.extreme_price - state.entry_price) / state.entry_price
            if not state.activated and gain_pct >= self.activation_pct:
                state.activated = True
            if state.activated:
                candidate = state.extreme_price - self._distance(state.extreme_price)
                if candidate > state.stop_price:
                    moved_pct = (candidate - state.stop_price) / max(state.stop_price, 1e-12)
                    state.stop_price = candidate
                    return False, moved_pct >= self.min_update_pct
        else:
            if bar_high >= state.stop_price:
                return True, False
            state.extreme_price = min(state.extreme_price, bar_low)
            gain_pct = (state.entry_price - state.extreme_price) / state.entry_price
            if not state.activated and gain_pct >= self.activation_pct:
                state.activated = True
            if state.activated:
                candidate = state.extreme_price + self._distance(state.extreme_price)
                if candidate < state.stop_price:
                    moved_pct = (state.stop_price - candidate) / max(state.stop_price, 1e-12)
                    state.stop_price = candidate
                    return False, moved_pct >= self.min_update_pct

        return False, False
