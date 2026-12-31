import ccxt

def sync_trailing_stop_order(
    exchange: ccxt.Exchange,
    symbol: str,
    side: str,               # position side: "long" or "short"
    amount: float,
    new_stop_price: float,
    open_stop_order_id: str | None,
) -> str:
    exit_side = "sell" if side == "long" else "buy"
    rounded_stop = float(exchange.price_to_precision(symbol, new_stop_price))
    rounded_amt = float(exchange.amount_to_precision(symbol, amount))

    if open_stop_order_id:
        try:
            exchange.cancel_order(open_stop_order_id, symbol)
        except ccxt.OrderNotFound:
            pass  # Already filled or canceled; reconcile position before placing new order

    params = {
        "stopPrice": rounded_stop,
        "reduceOnly": True,
    }
    order = exchange.create_order(symbol, "STOP_MARKET", exit_side, rounded_amt, None, params)
    return str(order["id"])
