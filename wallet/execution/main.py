from abc import ABC, abstractmethod
import ccxt

class Broker(ABC):
    @abstractmethod
    def get_equity_usdt(self, mark_prices: dict[str, float]) -> float: ...

    @abstractmethod
    def create_market_order(self, symbol: str, side: str, amount: float, ref_price: float) -> dict: ...

class PaperBroker(Broker):
    def __init__(self, initial_usdt: float = 10_000.0, fee_rate: float = 0.001, slippage_bps: float = 5.0):
        self.usdt = initial_usdt
        self.positions: dict[str, float] = {}
        self.fee_rate = fee_rate
        self.slippage = slippage_bps / 10_000

    def get_equity_usdt(self, mark_prices: dict[str, float]) -> float:
        pos_val = sum(qty * mark_prices[sym] for sym, qty in self.positions.items())
        return self.usdt + pos_val

    def create_market_order(self, symbol: str, side: str, amount: float, ref_price: float) -> dict:
        fill_price = ref_price * (1 + self.slippage if side == "buy" else 1 - self.slippage)
        notional = amount * fill_price
        fee = notional * self.fee_rate

        if side == "buy":
            if notional + fee > self.usdt:
                raise ValueError("Insufficient paper USDT")
            self.usdt -= (notional + fee)
            self.positions[symbol] = self.positions.get(symbol, 0.0) + amount
        else:
            if amount > self.positions.get(symbol, 0.0):
                raise ValueError("Insufficient paper asset balance")
            self.positions[symbol] -= amount
            self.usdt += (notional - fee)

        return {"symbol": symbol, "side": side, "amount": amount, "fill_price": fill_price, "fee": fee}

class LiveCCXTBroker(Broker):
    def __init__(self, exchange_id: str, api_key: str, secret: str):
        self.ex = getattr(ccxt, exchange_id)({"apiKey": api_key, "secret": secret, "enableRateLimit": True})

    def get_equity_usdt(self, mark_prices: dict[str, float]) -> float:
        bal = self.ex.fetch_balance()
        return float(bal["total"].get("USDT", 0.0))  # Expand to value non-USDT holdings via mark_prices

    def create_market_order(self, symbol: str, side: str, amount: float, ref_price: float) -> dict:
        return self.ex.create_order(symbol, "market", side, amount)

import argparse
import asyncio
from wallet_gate import BalanceBelowThresholdError, WalletBalanceListener, WalletSnapshot


async def run_ai_trader(snapshot: WalletSnapshot) -> None:
    # Replace with your actual AI_Trader execution loop.
    print(f"[trader] Active with ~${snapshot.balance_usd:.2f} USD equivalent.")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["watch", "run"], help="watch=auto-start, run=manual")
    args = parser.parse_args()

    listener = WalletBalanceListener(
        start_trader_cb=run_ai_trader,
        threshold_usd=50.0,
        poll_interval_sec=15.0,
    )

    if args.mode == "run":
        try:
            await listener.run_command()
        except BalanceBelowThresholdError as exc:
            print(str(exc))
            raise SystemExit(1)
        if listener._trader_task:
            await listener._trader_task
    else:
        await listener.listen_forever()


if __name__ == "__main__":
    asyncio.run(main())

