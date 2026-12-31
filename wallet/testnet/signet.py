import os
from dataclasses import dataclass

@dataclass
class TradePolicy:
    max_tx_sats: int = 50_000
    allowlist: set[str] = frozenset()

class GuardedSigner:
    def __init__(self, policy: TradePolicy):
        self.policy = policy
        # Load passphrase/KMS handle from env; keep raw WIF/xprv out of agent context
        self._key_ref = os.environ.get("BTC_SIGNER_KEY_REF")

    def approve_and_sign(self, to_address: str, amount_sats: int, unsigned_psbt: str) -> str:
        if amount_sats <= 0 or amount_sats > self.policy.max_tx_sats:
            raise ValueError("Amount outside policy limits")
        if self.policy.allowlist and to_address not in self.policy.allowlist:
            raise ValueError("Destination not allowlisted")
        if not self._key_ref:
            raise RuntimeError("Signer key reference not configured")

        # Replace with your actual PSBT signing call (e.g., HWI/hardware, KMS, or bitcoinlib)
        return f"SIGNED_PSBT({to_address}:{amount_sats}:{unsigned_psbt[:12]}...)"
