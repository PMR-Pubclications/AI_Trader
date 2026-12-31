from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from broker import Broker, FillResult
from risk.scale_out_manager import ScaleOutController, ScaledPosition, StepAction

Side = Literal["long", "short"]


@dataclass
class MarginPosition:
    symbol: str
    side: Side
    qty: float
    entry_price: float
    collateral_usdt: float

    def unrealized_pnl(self, mark_price: float) -> float:
        if self.side == "long":
            return (mark_price - self.entry_price) * self.qty
        return (self.entry_price - mark_price) * self.qty

    def maintenance_margin(self, mark_price: float, maint_margin_rate: float) -> float:
        return abs(self.qty) * mark_price * maint_margin_rate

    def is_liquidated(self, wick_price: float, maint_margin_rate: float) -> bool:
        equity_at_wick = self.collateral_usdt + self.unrealized_pnl(wick_price)
        return equity_at_wick <= self.maintenance_margin(wick_price, maint_margin_rate)


class MarginPaperBroker(Broker):
    def __init__(
        self,
        initial_usdt: float = 10_000.0,
        fee_rate: float = 0.001,
        slippage_bps: float = 5.0,
        leverage: float = 3.0,
        maint_margin_rate: float = 0.01,          # 1% maintenance margin
        liquidation_fee_rate: float = 0.005,      # 0.5% liquidation penalty
        controller: ScaleOutController | None = None,
    ) -> None:
        if leverage <= 0:
            raise ValueError("leverage must be positive")
        self.cash_usdt = initial_usdt
        self.fee_rate = fee_rate
        self.slippage = slippage_bps / 10_000
        self.leverage = leverage
        self.maint_margin_rate = maint_margin_rate
        self.liquidation_fee_rate = liquidation_fee_rate
        self.controller = controller
        self.margin_positions: dict[str, MarginPosition] = {}
        self.open_trades: dict[str, ScaledPosition] = {}
        self.realized_pnl_usdt: float = 0.0
        self.liquidations: list[dict] = []

    def _force_liquidate(self, symbol: str, wick_price: float) -> FillResult:
        pos = self.margin_positions.pop(symbol)
        self.open_trades.pop(symbol, None)

        exit_side = "sell" if pos.side == "long" else "buy"
        notional = pos.qty * wick_price
        liq_fee = notional * self.liquidation_fee_rate
        pnl = pos.unrealized_pnl(wick_price)

        # Exchanges cap losses at posted collateral (ADL/insurance fund handles deficits)
        net_returned = max(0.0, pos.collateral_usdt + pnl - liq_fee)
        realized_delta = net_returned - pos.collateral_usdt

        self.cash_usdt += net_returned
        self.realized_pnl_usdt += realized_delta

        event = {
            "symbol": symbol,
            "side": pos.side,
            "qty": pos.qty,
            "liq_price": wick_price,
            "liq_fee": liq_fee,
            "realized_delta": realized_delta,
        }
        self.liquidations.append(event)

        return FillResult(
            symbol=symbol,
            side=exit_side,
            amount=pos.qty,
            fill_price=wick_price,
            fee=liq_fee,
            order_id="paper-liquidation",
        )

    def step_bar(
        self, symbol: str, bar_high: float, bar_low: float, last_price: float
    ) -> list[FillResult]:
        margin_pos = self.margin_positions.get(symbol)
        if margin_pos is None:
            return []

        # 1. Worst-case wick check BEFORE TP1 or trailing-stop logic
        wick_price = bar_low if margin_pos.side == "long" else bar_high
        if margin_pos.is_liquidated(wick_price, self.maint_margin_rate):
            return [self._force_liquidate(symbol, wick_price)]

        # 2. Normal scale-out / trailing-stop lifecycle
        if self.controller is None or symbol not in self.open_trades:
            return []
        pos = self.open_trades[symbol]
        action = self.controller.on_bar(pos, bar_high, bar_low, last_price)
        fills = self.apply_position_step(pos, action, last_price)
        if pos.remaining_qty <= 0:
            del self.open_trades[symbol]
        return fills
