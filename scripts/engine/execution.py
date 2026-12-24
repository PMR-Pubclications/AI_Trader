from .audit import AuditLogger
from .models import MarketTick, OrderIntent, OrderStatus, Signal
from .risk_gate import RiskGate


class ExecutionRouter:
    def __init__(self, risk_gate: RiskGate, audit: AuditLogger, mode: str = "shadow", broker_adapter=None):
        self.risk_gate = risk_gate
        self.audit = audit
        self.mode = mode  # "shadow" | "paper" | "live"
        self.broker = broker_adapter

    def handle_signal(self, signal: Signal, tick: MarketTick, est_cost_bps: float) -> OrderIntent | None:
        approved, reason, intent = self.risk_gate.evaluate(signal, tick, est_cost_bps)
        if not approved or intent is None:
            self.audit.log(signal, tick, False, reason, None)
            return None

        if self.mode == "shadow":
            intent.status = OrderStatus.SHADOW_FILLED
            intent.reason = "Shadow mode: hypothetical fill logged"
        elif self.mode in ("paper", "live"):
            if self.broker is None:
                raise RuntimeError(f"Broker adapter required for mode={self.mode}")
            # Pass intent.client_order_id to guarantee idempotency across retries
            self.broker.submit_limit_order(intent)
            intent.status = OrderStatus.SUBMITTED
            self.risk_gate.mark_executed(intent.symbol)

        self.audit.log(signal, tick, True, reason, intent)
        return intent
