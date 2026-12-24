from dataclasses import dataclass
from pathlib import Path
import sqlite3
import time


@dataclass(frozen=True)
class WalletConfig:
    cold_vault_address: str               # Public receive address for air-gapped cold vault
    network: str = "mainnet"              # "mainnet" | "testnet" | "signet"
    gas_reserve_partition_pct: float = 15.0
    gas_reserve_partition_cap_btc: float = 0.002
    min_fee_reserve_btc: float = 0.0005
    max_hot_balance_btc: float = 0.02
    dust_threshold_btc: float = 0.0005
    rbf_enabled: bool = True


def validate_btc_address(address: str, network: str = "mainnet") -> bool:
    addr = (address or "").strip()
    if not addr or len(addr) < 26:
        return False
    net = network.lower()
    if net == "mainnet":
        return addr.startswith(("bc1", "1", "3"))
    if net in ("testnet", "signet"):
        return addr.startswith(("tb1", "m", "n", "2"))
    return False


class WalletManager:
    def __init__(self, config: WalletConfig, signer_client=None, db_path: str = "data/audit.db"):
        if not validate_btc_address(config.cold_vault_address, config.network):
            raise ValueError(f"Invalid BTC address for network={config.network}: {config.cold_vault_address}")
        self.config = config
        self.signer = signer_client
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self._init_tables()

    def _init_tables(self):
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS gas_partitions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                tx_id TEXT NOT NULL,
                tx_amount_btc REAL NOT NULL,
                partition_btc REAL NOT NULL,
                reserve_balance_btc REAL NOT NULL,
                below_floor INTEGER NOT NULL
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS sweep_proposals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                destination TEXT NOT NULL,
                amount_btc REAL NOT NULL,
                remaining_hot_btc REAL NOT NULL,
                reserve_btc REAL NOT NULL,
                rbf INTEGER NOT NULL,
                status TEXT NOT NULL
            )
        """)
        self.conn.commit()

    def partition_gas_reserve(self, tx_id: str, tx_amount_btc: float, current_reserve_btc: float) -> dict:
        """Carves out 15% (up to cap) of a transaction's BTC amount into the gas reserve partition."""
        if tx_amount_btc <= 0:
            return {"partition_btc": 0.0, "new_reserve_btc": current_reserve_btc, "below_floor": False}

        raw_partition = tx_amount_btc * (self.config.gas_reserve_partition_pct / 100.0)
        partition_btc = round(min(raw_partition, self.config.gas_reserve_partition_cap_btc), 8)
        net_tx_btc = round(max(0.0, tx_amount_btc - partition_btc), 8)
        new_reserve_btc = round(current_reserve_btc + partition_btc, 8)
        below_floor = new_reserve_btc < self.config.min_fee_reserve_btc

        self.conn.execute(
            """
            INSERT INTO gas_partitions (ts, tx_id, tx_amount_btc, partition_btc, reserve_balance_btc, below_floor)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (time.time(), tx_id, tx_amount_btc, partition_btc, new_reserve_btc, int(below_floor)),
        )
        self.conn.commit()

        return {
            "tx_id": tx_id,
            "net_tx_btc": net_tx_btc,
            "partition_btc": partition_btc,
            "new_reserve_btc": new_reserve_btc,
            "below_floor": below_floor,
        }

    def get_hot_balance_btc(self) -> float:
        if self.signer is None:
            return 0.0
        return float(self.signer.get_balance("BTC"))

    def build_cold_sweep(self, reserve_balance_btc: float) -> dict | None:
        """Creates a guarded, human-reviewed sweep proposal while protecting the gas reserve floor."""
        hot_balance = self.get_hot_balance_btc()
        spendable_above_reserve = max(0.0, hot_balance - max(reserve_balance_btc, self.config.min_fee_reserve_btc))
        excess_over_float = max(0.0, hot_balance - self.config.max_hot_balance_btc)
        sweep_amount = round(min(spendable_above_reserve, excess_over_float), 8)

        if sweep_amount < self.config.dust_threshold_btc:
            return None

        remaining_hot = round(hot_balance - sweep_amount, 8)
        proposal = {
            "action": "SWEEP_TO_COLD",
            "destination": self.config.cold_vault_address,
            "amount_btc": sweep_amount,
            "remaining_hot_btc": remaining_hot,
            "reserve_btc": reserve_balance_btc,
            "network": self.config.network,
            "rbf": self.config.rbf_enabled,
            "requires_manual_qr_sign": True,
        }

        self.conn.execute(
            """
            INSERT INTO sweep_proposals (ts, destination, amount_btc, remaining_hot_btc, reserve_btc, rbf, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                time.time(),
                proposal["destination"],
                proposal["amount_btc"],
                proposal["remaining_hot_btc"],
                proposal["reserve_btc"],
                int(proposal["rbf"]),
                "PROPOSED_MANUAL_REVIEW",
            ),
        )
        self.conn.commit()
        return proposal
