import ccxt

def execute_with_exchange_stop(
    exchange: ccxt.Exchange,
    symbol: str,
    side: str,
    raw_amount: float,
    raw_stop_price: float,
    *,
    is_contract: bool = True,
) -> dict:
    exchange.load_markets()
    market = exchange.market(symbol)

    amount = float(exchange.amount_to_precision(symbol, raw_amount))
    stop_price = float(exchange.price_to_precision(symbol, raw_stop_price))

    limits = market.get("limits", {}).get("amount", {})
    min_amt = limits.get("min")
    if min_amt is not None and amount < min_amt:
        raise ValueError(f"Rounded amount {amount} below market min {min_amt}")

    # 1. Entry order
    entry_order = exchange.create_order(symbol, "market", side, amount)

    # 2. Exchange-side stop-loss (opposite side, reduceOnly on derivatives)
    exit_side = "sell" if side == "buy" else "buy"
    params = {"stopPrice": stop_price}
    if is_contract:
        params["reduceOnly"] = True

    # Note: order type & trigger key vary by venue (e.g., STOP_MARKET,
    # triggerPrice, or unified stopLoss params); verify against exchange.describe().
    stop_order = exchange.create_order(
        symbol,
        "STOP_MARKET" if is_contract else "stop_loss_limit",
        exit_side,
        amount,
        None,
        params,
    )
    return {"entry": entry_order, "stop": stop_order}
