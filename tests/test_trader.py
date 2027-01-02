from __future__ import annotations

import hashlib
import hmac
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from engineer_defense_bridge import make_bot_guard, verify_known_signature
from scripts.deploy.api import load_config
from scripts.deploy.eod_sweep import OpenPosition, load_paxg_wallet, run_eod_sweep
from scripts.deploy.mining_funding import compute_mining_allocation, load_btc_wallet
from scripts.deploy.plaid_client import build_plaid_client
from scripts.engine.execution import ExecutionRouter
from scripts.engine.models import MarketTick, OrderSide, OrderStatus, Signal
from scripts.engine.risk_gate import RiskGate


ROOT = Path(__file__).resolve().parents[1]


class TraderRuntimeTests(unittest.TestCase):
    def test_cli_loads_config_outside_repository_working_directory(self):
        with tempfile.TemporaryDirectory() as working_directory:
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "main.py"),
                    "--symbol",
                    "BTC-USD",
                    "--score",
                    "0.6",
                    "--volatility",
                    "0.02",
                ],
                cwd=working_directory,
                check=True,
                capture_output=True,
                text=True,
            )

        self.assertIn("'mode': 'paper'", result.stdout)
        self.assertIn("'approved_for_execution': False", result.stdout)

    def test_engine_modules_execute_shadow_orders_after_model_filename_repair(self):
        policy = {
            "max_daily_drawdown_pct": 2,
            "max_tick_age_seconds": 5,
            "min_edge_after_fees_bps": 15,
            "per_symbol_cooldown_seconds": 60,
            "max_notional_per_order_usd": 250,
            "max_total_exposure_usd": 1_000,
            "max_open_positions": 3,
        }
        gate = RiskGate(policy)
        signal = Signal(
            symbol="BTC-USD",
            side=OrderSide.BUY,
            confidence=0.8,
            expected_edge_bps=30,
            target_notional_usd=100,
            model_version="test",
        )
        tick = MarketTick("BTC-USD", 99.0, 101.0, time.time())

        class Audit:
            def log(self, *args):
                self.record = args

        intent = ExecutionRouter(gate, Audit(), mode="shadow").handle_signal(
            signal,
            tick,
            est_cost_bps=5,
        )

        self.assertIsNotNone(intent)
        self.assertEqual(intent.status, OrderStatus.SHADOW_FILLED)

    def test_dry_run_receipts_do_not_require_wallet_secrets(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(load_paxg_wallet(required=False))
            self.assertIsNone(load_btc_wallet(required=False))

        sweep = run_eod_sweep(
            [OpenPosition("p1", "BTC-USD", "LONG", 0.01, 100.0, 110.0, 110.0)],
            paxg_wallet=None,
            dry_run=True,
        )
        allocation = compute_mining_allocation(
            total_profit_btc=0.002,
            btc_wallet=None,
            dry_run=True,
        )
        self.assertIsNone(sweep["paxg_transfer"]["destination_wallet"])
        self.assertEqual(sweep["paxg_transfer"]["status"], "DRY_RUN")
        self.assertIsNone(allocation.source_wallet_suffix)
        self.assertTrue(allocation.dry_run)

    def test_live_sweep_and_mining_fail_closed_without_wallets(self):
        with self.assertRaisesRegex(ValueError, "wallet"):
            run_eod_sweep([], paxg_wallet=None, dry_run=False)
        with self.assertRaisesRegex(ValueError, "wallet"):
            compute_mining_allocation(0.002, btc_wallet=None, dry_run=False)

    def test_dry_run_inputs_reject_non_finite_values(self):
        with self.assertRaisesRegex(ValueError, "finite"):
            compute_mining_allocation(float("nan"), btc_wallet=None)
        with self.assertRaisesRegex(ValueError, "trail_pct"):
            run_eod_sweep([], paxg_wallet=None, trail_pct=float("nan"))

    def test_engineer_guard_checks_signed_payload(self):
        signing_key = b"test-key-that-is-long-enough-for-hmac"
        guard = make_bot_guard("AI_Trader", (ROOT,))
        payload = {"action": "HOLD"}
        signature = hmac.new(
            signing_key,
            json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode(),
            hashlib.sha256,
        ).hexdigest()
        self.assertTrue(verify_known_signature(guard, payload, signature, signing_key))
        self.assertFalse(verify_known_signature(guard, payload, "0" * 64, signing_key))
        modified_payload = {"note": "hidden\u200bcontrol"}
        modified_signature = hmac.new(
            signing_key,
            json.dumps(
                modified_payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode(),
            hashlib.sha256,
        ).hexdigest()
        self.assertFalse(
            verify_known_signature(
                guard,
                modified_payload,
                modified_signature,
                signing_key,
            )
        )

    def test_engineer_guard_enforces_https_and_exact_host(self):
        guard = make_bot_guard("AI_Trader.test", (ROOT,), allowed_hosts=("api.example.com",))
        self.assertEqual(guard.validate_host("https://api.example.com/path"), "api.example.com")
        with self.assertRaises(PermissionError):
            guard.validate_host("https://api.example.com.evil.test/path")
        with self.assertRaises(PermissionError):
            guard.validate_host("http://api.example.com/path")

    def test_config_is_loaded_from_repository_root(self):
        config = load_config()
        self.assertEqual(config["annon_assistant"]["mode"], "paper")
        self.assertTrue(config["execution"]["dry_run_default"])

    def test_plaid_legacy_client_is_constructible_with_current_sdk(self):
        with patch.dict(
            os.environ,
            {"PLAID_CLIENT_ID": "client-id", "PLAID_SECRET": "sandbox-secret"},
        ):
            client = build_plaid_client("sandbox")
        self.assertIsNotNone(client)
        client.api_client.close()


if __name__ == "__main__":
    unittest.main()
