import os
import time
from bitcoinlib.services.services import Service
from bitcoinlib.wallets import Wallet, wallet_exists


def open_testnet_wallet(name: str = "AITraderWallet") -> Wallet:
    if not wallet_exists(name):
        raise RuntimeError(
            f"Wallet '{name}' does not exist in bitcoinlib's local DB. "
            "Create it first with Wallet.create(..., network='testnet')."
        )
    return Wallet(name)


def wait_for_deposit(
    wallet: Wallet,
    min_balance_sats: int,
    *,
    poll_seconds: int = 15,
    timeout_seconds: int = 600,
) -> int:
    deadline = time.monotonic() + timeout_seconds
    addr = wallet.get_key().address
    print(f"Waiting for at least {min_balance_sats} sats at {addr}...")

    while time.monotonic() < deadline:
        wallet.scan()  # refreshes UTXOs/transactions via configured providers
        balance_sats = int(wallet.balance())
        print(f"Current balance: {balance_sats} sats")
        if balance_sats >= min_balance_sats:
            return balance_sats
        time.sleep(poll_seconds)

    raise TimeoutError(f"Timed out waiting for {min_balance_sats} sats on {addr}")


def estimate_capped_fee_sats(
    network: str = "testnet",
    blocks: int = 3,
    max_fee_rate_sat_vb: float = 20.0,
    estimated_vbytes: int = 141,  # ~1 SegWit input + 2 outputs
    max_total_fee_sats: int = 5_000,
) -> int:
    """Estimate fee from service providers, then clamp to hard policy caps."""
    svc = Service(network=network)
    # bitcoinlib estimatefee returns sats/kB
    fee_per_kb = float(svc.estimatefee(blocks))
    raw_sat_vb = fee_per_kb / 1000.0
    capped_sat_vb = min(raw_sat_vb, max_fee_rate_sat_vb)
    fee_sats = int(round(capped_sat_vb * estimated_vbytes))
    return min(max(fee_sats, 250), max_total_fee_sats)


def send_with_fee_cap(
    wallet: Wallet,
    to_address: str,
    amount_sats: int,
    *,
    max_total_fee_sats: int = 5_000,
    max_fee_rate_sat_vb: float = 20.0,
    min_confirms: int = 0,
) -> str:
    if amount_sats <= 0:
        raise ValueError("amount_sats must be positive")

    fee_sats = estimate_capped_fee_sats(
        network="testnet",
        max_fee_rate_sat_vb=max_fee_rate_sat_vb,
        max_total_fee_sats=max_total_fee_sats,
    )
    if fee_sats > max_total_fee_sats:
        raise ValueError(f"Fee {fee_sats} exceeds cap {max_total_fee_sats}")

    # Build/sign without broadcasting first so we can verify the exact fee
    tx = wallet.send_to(
        to_address,
        amount_sats,
        fee=fee_sats,
        min_confirms=min_confirms,
        broadcast=False,
    )
    actual_fee = int(getattr(tx, "fee", fee_sats) or 0)
    if actual_fee > max_total_fee_sats:
        raise RuntimeError(f"Aborting broadcast: tx fee {actual_fee} > cap {max_total_fee_sats}")

    tx.send()
    return str(tx.txid)


if __name__ == "__main__":
    wallet_name = os.environ.get("BTC_WALLET_NAME", "AITraderWallet")
    dest_address = os.environ.get("BTC_DEST_ADDRESS", "")
    amount_sats = int(os.environ.get("BTC_SEND_SATS", "10000"))
    max_fee_sats = int(os.environ.get("BTC_MAX_FEE_SATS", "5000"))

    if not dest_address:
        raise SystemExit("Set BTC_DEST_ADDRESS before sending.")

    w = open_testnet_wallet(wallet_name)
    wait_for_deposit(w, min_balance_sats=amount_sats + max_fee_sats)
    txid = send_with_fee_cap(
        w,
        to_address=dest_address,
        amount_sats=amount_sats,
        max_total_fee_sats=max_fee_sats,
        max_fee_rate_sat_vb=20.0,
    )
    print("Broadcasted txid:", txid)
