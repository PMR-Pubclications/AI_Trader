import base64
import json
import urllib.request
from decimal import Decimal


class MempoolWatcher:
    """Read-only REST client for mempool.space (mainnet, signet, or testnet)."""

    BASE_URLS = {
        "mainnet": "https://mempool.space/api",
        "signet": "https://mempool.space/signet/api",
        "testnet": "https://mempool.space/testnet/api",
    }

    def __init__(self, network: str = "signet", timeout: float = 10.0):
        if network not in self.BASE_URLS:
            raise ValueError(f"Unsupported mempool network: {network}")
        self.base_url = self.BASE_URLS[network]
        self.timeout = timeout

    def _get_json(self, path: str):
        url = f"{self.base_url}{path}"
        req = urllib.request.Request(url, headers={"User-Agent": "AI-trader/1.0"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def get_address_balance_btc(self, address: str) -> dict:
        data = self._get_json(f"/address/{address}")
        chain = data.get("chain_stats", {})
        mempool = data.get("mempool_stats", {})
        confirmed_sats = chain.get("funded_txo_sum", 0) - chain.get("spent_txo_sum", 0)
        unconfirmed_sats = mempool.get("funded_txo_sum", 0) - mempool.get("spent_txo_sum", 0)
        return {
            "confirmed_btc": round(confirmed_sats / 1e8, 8),
            "unconfirmed_btc": round(unconfirmed_sats / 1e8, 8),
            "tx_count": chain.get("tx_count", 0),
        }

    def get_recommended_fees(self) -> dict:
        return self._get_json("/v1/fees/recommended")


class BitcoinCoreRPCAdapter:
    """Minimal JSON-RPC client for a local Bitcoin Core hot wallet / node."""

    def __init__(self, rpc_url: str, rpc_user: str, rpc_password: str, wallet_name: str = "hot", timeout: float = 15.0):
        self.rpc_url = rpc_url.rstrip("/")
        self.wallet_name = wallet_name
        self.timeout = timeout
        token = base64.b64encode(f"{rpc_user}:{rpc_password}".encode()).decode()
        self._auth_header = f"Basic {token}"

    def call(self, method: str, params: list | None = None, per_wallet: bool = False):
        endpoint = f"{self.rpc_url}/wallet/{self.wallet_name}" if per_wallet else self.rpc_url
        payload = json.dumps({"jsonrpc": "1.1", "id": "ai-trader", "method": method, "params": params or []}).encode()
        req = urllib.request.Request(
            endpoint,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": self._auth_header,
            },
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        if body.get("error"):
            raise RuntimeError(f"RPC error ({method}): {body['error']}")
        return body["result"]

    def get_balance(self, asset: str = "BTC") -> float:
        if asset.upper() != "BTC":
            raise ValueError(f"Unsupported asset for BitcoinCoreRPCAdapter: {asset}")
        bal = self.call("getbalance", per_wallet=True)
        return float(Decimal(str(bal)))

    def broadcast_raw_tx(self, signed_hex: str) -> str:
        return self.call("sendrawtransaction", [signed_hex], per_wallet=False)

    def create_funded_psbt(
        self,
        destination_address: str,
        amount_btc: float,
        fee_rate_sat_vb: float | None = None,
        subtract_fee_from_output: bool = False,
        replaceable: bool = True,
        locktime: int = 0,
        bip32derivs: bool = True,
    ) -> dict:
        """Creates an unsigned, funded PSBT for cold-vault sweep proposals.

        Calls Bitcoin Core's `walletcreatefundedpsbt` with empty inputs so the
        hot wallet selects coins automatically and attaches UTXO/script metadata.
        Returns {"psbt": str, "fee": float, "changepos": int}.
        """
        if amount_btc <= 0:
            raise ValueError(f"amount_btc must be positive, got {amount_btc}")

        inputs: list[dict] = []  # Empty => Bitcoin Core auto-selects wallet UTXOs
        outputs = [{destination_address: f"{amount_btc:.8f}"}]

        options: dict = {"replaceable": replaceable}
        if fee_rate_sat_vb is not None:
            options["fee_rate"] = round(float(fee_rate_sat_vb), 2)
        if subtract_fee_from_output:
            options["subtractFeeFromOutputs"] = [0]

        return self.call(
            "walletcreatefundedpsbt",
            [inputs, outputs, locktime, options, bip32derivs],
            per_wallet=True,
        )

