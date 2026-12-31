from dataclasses import dataclass
from typing import Literal
from risk.trailing_stop import TrailingStopManager, TrailingStopState

Side = Literal["long", "short"]

@dataclass
class ScaledPosition:
    symbol: str
    side: Side
    entry_price: float
    initial_stop: float
    total_qty: float
    remaining_qty: float
    tp1_filled: bool = False
    breakeven_set: bool = False
    stop_order_id: str | None = None
    trail_state: TrailingStopState | None = None

    @property
    def r_distance(self) -> float:
        return abs(self.entry_price - self.initial_stop)

    @property
    def tp1_price(self) -> float:
        return (
            self.entry_price + 1.5 * self.r_distance
            if self.side == "long"
            else self.entry_price - 1.5 * self.r_distance
        )

@dataclass
class StepAction:
    exit_qty: float = 0.0
    exit_reason: str | None = None          # "TP1_50PCT" | "STOP_OUT"
    new_stop_price: float | None = None
    sync_stop_order: bool = False

class ScaleOutController:
    def __init__(
        self,
        runner_trail: TrailingStopManager,
        *,
        tp1_fraction: float = 0.5,
        be_buffer_pct: float = 0.001,       # ~0.1% to cover taker fees on BE exit
    ):
        self.runner_trail = runner_trail
        self.tp1_fraction = tp1_fraction
        self.be_buffer_pct = be_buffer_pct

    def _breakeven_price(self, pos: ScaledPosition) -> float:
        buf = pos.entry_price * self.be_buffer_pct
        return pos.entry_price + buf if pos.side == "long" else pos.entry_price - buf

    def on_bar(
        self,
        pos: ScaledPosition,
        bar_high: float,
        bar_low: float,
        last_price: float,
    ) -> StepAction:
        if pos.remaining_qty <= 0:
            return StepAction()

        is_long = pos.side == "long"
        active_stop = pos.trail_state.stop_price if pos.trail_state else pos.initial_stop

        # 1. Check stop-out BEFORE taking TP1 on ambiguous/gap bars
        hit_stop = (bar_low <= active_stop) if is_long else (bar_high >= active_stop)
        if hit_stop:
            qty = pos.remaining_qty
            pos.remaining_qty = 0.0
            return StepAction(exit_qty=qty, exit_reason="STOP_OUT")

        # 2. Scale out 50% at 1.5R and move remaining stop to breakeven
        hit_tp1 = (bar_high >= pos.tp1_price) if is_long else (bar_low <= pos.tp1_price)
        action = StepAction()

        if not pos.tp1_filled and hit_tp1:
            tp_qty = pos.total_qty * self.tp1_fraction
            tp_qty = min(tp_qty, pos.remaining_qty)
            pos.remaining_qty -= tp_qty
            pos.tp1_filled = True

            be_stop = self._breakeven_price(pos)
            pos.breakeven_set = True
            pos.trail_state = TrailingStopState(
                side=pos.side,
                entry_price=pos.entry_price,
                stop_price=be_stop,
                extreme_price=bar_high if is_long else bar_low,
                activated=True,
            )
            action.exit_qty = tp_qty
            action.exit_reason = "TP1_50PCT"
            action.new_stop_price = be_stop
            action.sync_stop_order = True

            if pos.remaining_qty <= 0:
                return action

        # 3. Trail the remaining runner once TP1/breakeven is active
        if pos.tp1_filled and pos.trail_state is not None:
            should_exit, needs_replace = self.runner_trail.update(
                pos.trail_state, bar_high, bar_low, last_price
            )
            if should_exit:
                qty = pos.remaining_qty
                pos.remaining_qty = 0.0
                return StepAction(exit_qty=qty, exit_reason="STOP_OUT")
            if needs_replace:
                action.new_stop_price = pos.trail_state.stop_price
                action.sync_stop_order = True

        return action
