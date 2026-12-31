import os
import ccxt


def create_exchange_from_env() -> ccxt.Exchange:
    exchange_id = os.environ.get("CCXT_EXCHANGE_ID", "binance").lower()
    api_key = os.environ.get("CCXT_API_KEY")
    api_secret = os.environ.get("CCXT_API_SECRET")
    api_password = os.environ.get("CCXT_API_PASSWORD")  # only for exchanges requiring a passphrase
    use_sandbox = os.environ.get("CCXT_SANDBOX", "true").lower() in {"1", "true", "yes"}

    if not api_key or not api_secret:
        raise RuntimeError("Set CCXT_API_KEY and CCXT_API_SECRET in environment variables.")

    config: dict = {
        "apiKey": api_key,
        "secret": api_secret,
        "enableRateLimit": True,
    }
    if api_password:
        config["password"] = api_password

    exchange_cls = getattr(ccxt, exchange_id)
    exchange: ccxt.Exchange = exchange_cls(config)

    # MUST be the very first call after creating the instance
    if use_sandbox:
        exchange.set_sandbox_mode(True)

    return exchange


def print_funded_balances(exchange: ccxt.Exchange) -> dict[str, float]:
    balance = exchange.fetch_balance()
    totals = balance.get("total") or {}
    free = balance.get("free") or {}
    used = balance.get("used") or {}

    funded: dict[str, float] = {}
    for asset, total_amt in totals.items():
        if total_amt and float(total_amt) > 0:
            total_f = float(total_amt)
            free_f = float(free.get(asset, 0.0) or 0.0)
            used_f = float(used.get(asset, 0.0) or 0.0)
            funded[asset] = total_f
            print(f"{asset:>8} | total: {total_f:.6f} | free: {free_f:.6f} | used: {used_f:.6f}")

    if not funded:
        print("No funded balances found (check your testnet faucet / account funding).")

    return funded


if __name__ == "__main__":
    ex = create_exchange_from_env()
    try:
        print(f"Connected to {ex.id} (sandbox={os.environ.get('CCXT_SANDBOX', 'true')})")
        print_funded_balances(ex)
    except ccxt.AuthenticationError as exc:
        print(f"Authentication failed (check testnet vs. live keys): {exc}")
    except (ccxt.RequestTimeout, ccxt.ExchangeNotAvailable) as exc:
        print(f"Exchange unreachable: {exc}")
