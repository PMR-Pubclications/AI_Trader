from dataclasses import dataclass

@dataclass
class CircuitBreaker:
    max_daily_loss_pct: float = 0.03     # 3% daily loss limit
    max_total_drawdown_pct: float = 0.10 # 10% peak-to-trough limit
    tripped: bool = False
    trip_reason: str = ""

    def __post_init__(self):
        self.peak_equity: float = 0.0
        self.day_start_equity: float = 0.0

    def reset_day(self, current_equity: float) -> None:
        self.day_start_equity = current_equity
        self.peak_equity = max(self.peak_equity, current_equity)

    def update(self, current_equity: float) -> bool:
        if self.peak_equity == 0.0:
            self.reset_day(current_equity)

        self.peak_equity = max(self.peak_equity, current_equity)

        total_dd = (self.peak_equity - current_equity) / self.peak_equity
        daily_dd = (self.day_start_equity - current_equity) / self.day_start_equity

        if total_dd >= self.max_total_drawdown_pct:
            self.tripped = True
            self.trip_reason = f"Total drawdown {total_dd:.2%} >= {self.max_total_drawdown_pct:.2%}"
        elif daily_dd >= self.max_daily_loss_pct:
            self.tripped = True
            self.trip_reason = f"Daily loss {daily_dd:.2%} >= {self.max_daily_loss_pct:.2%}"

        return not self.tripped
