from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
import ccxt

from risk.scale_out_manager import ScaleOutController, ScaledPosition, StepAction
from execution.ccxt_trailing import sync_trailing_stop_order


@dataclass
class FillResult:
    symbol: str
    side: str
    amount: float
    fill_price: float
    fee: float
    order_id: str | None = None


class Broker(ABC):
    @abstractmethod
    def get_equity_usdt(self, mark_prices: dict[str, float]) -> float: ...

    @abstractmethod
    def create_market_order(
        self, symbol: str, side: str, amount: float, ref_price: float
    ) -> FillResult: ...

    @abstractmethod
    def apply_position_step(
        self, pos: ScaledPosition, action: StepAction, ref_price: float
    ) -> list[FillResult]: ...


class PaperBroker(Broker):
    def __init__(
        self,
        initial_usdt: float = 10_000.0,
        fee_rate: float = 0.001,
        slippage_bps: float = 5.0,
        controller: ScaleOutController | None = None,
    ) -> None:
        self.usdt = initial_usdt
        self.positions: dict[str, float] = {}
        self.fee_rate = fee_rate
        self.slippage = slippage_bps / 10_000
        self.controller = controller
        self.open_trades: dict[str, ScaledPosition] = {}

    def get_equity_usdt(self, mark_prices: dict[str, float]) -> float:
        pos_val = sum(
            qty * mark_prices.get(sym, 0.0) for sym, qty in self.positions.items()
        )
        return self.usdt + pos_val

    def create_market_order(
        self, symbol: str, side: str, amount: float, ref_price: float
    ) -> FillResult:
        fill_price = ref_price * (1 + self.slippage if side == "buy" else 1 - self.slippage)
        notional = amount * fill_price
        fee = notional * self.fee_rate

        if side == "buy":
            if notional + fee > self.usdt:
                raise ValueError("Insufficient paper USDT")
            self.usdt -= notional + fee
            self.positions[symbol] = self.positions.get(symbol, 0.0) + amount
        elif side == "sell":
            if amount > self.positions.get(symbol, 0.0):
                raise ValueError("Insufficient paper asset balance")
            self.positions[symbol] -= amount
            self.usdt += notional - fee
        else:
            raise ValueError(f"Unsupported side: {side}")

        return FillResult(
            symbol=symbol,
            side=side,
            amount=amount,
            fill_price=fill_price,
            fee=fee,
            order_id="paper",
        )

    def apply_position_step(
        self, pos: ScaledPosition, action: StepAction, ref_price: float
    ) -> list[FillResult]:
        fills: list[FillResult] = []
        exit_side = "sell" if pos.side == "long" else "buy"

        if action.exit_qty > 0:
            fills.append(
                self.create_market_order(pos.symbol, exit_side, action.exit_qty, ref_price)
            )
        return fills

    def step_bar(
        self,
        symbol: str,
        bar_high: float,
        bar_low: float,
        last_price: float,
    ) -> list[FillResult]:
        if self.controller is None or symbol not in self.open_trades:
            return []
        pos = self.open_trades[symbol]
        action = self.controller.on_bar(pos, bar_high, bar_low, last_price)
        fills = self.apply_position_step(pos, action, last_price)
        if pos.remaining_qty <= 0:
            del self.open_trades[symbol]
        return fills


class LiveCCXTBroker(Broker):
    def __init__(self, exchange: ccxt.Exchange, markets_loaded: bool = False) -> None:
        self.ex = exchange
        if not markets_loaded:
            self.ex.load_markets()

    def get_equity_usdt(self, mark_prices: dict[str, float]) -> float:
        bal = self.ex.fetch_balance()
        total = bal.get("total") or {}
        equity = float(total.get("USDT", 0.0) or 0.0)
        for asset, qty in total.items():
            if asset == "USDT" or not qty:
                continue
            qty_f = float(qty)
            if qty_f <= 0:
                continue
            price = mark_prices.get(f"{asset}/USDT")
            if price is not None:
                equity += qty_f * price
        return equity

    def create_market_order(
        self, symbol: str, side: str, amount: float, ref_price: float
    ) -> FillResult:
        amt = float(self.ex.amount_to_precision(symbol, amount))
        order: dict[str, Any] = self.ex.create_order(symbol, "market", side, amt)
        filled = float(order.get("filled") or amt)
        avg_price = float(order.get("average") or ref_price)
        fee_info = order.get("fee") or {}
        fee = float(fee_info.get("cost") or 0.0)
        return FillResult(
            symbol=symbol,
            side=side,
            amount=filled,
            fill_price=avg_price,
            fee=fee,
            order_id=str(order.get("id", "")),
        )

    def apply_position_step(
        self, pos: ScaledPosition, action: StepAction, ref_price: float
    ) -> list[FillResult]:
        fills: list[FillResult] = []
        exit_side = "sell" if pos.side == "long" else "buy"

        if action.exit_qty > 0:
            fills.append(
                self.create_market_order(pos.symbol, exit_side, action.exit_qty, ref_price)
            )

        if action.sync_stop_order and action.new_stop_price is not None and pos.remaining_qty > 0:
            pos.stop_order_id = sync_trailing_stop_order(
                exchange=self.ex,
                symbol=pos.symbol,
                side=pos.side,
                amount=pos.remaining_qty,
                new_stop_price=action.new_stop_price,
                open_stop_order_id=pos.stop_order_id,
            )
        return fills


