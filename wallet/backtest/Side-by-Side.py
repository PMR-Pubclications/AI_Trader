df = fetch_ohlcv_df("binance", "BTC/USDT", timeframe="4h", limit=1000)

# Example trend entry (replace with your AI/strategy signal)
fast = df["close"].ewm(span=20, adjust=False).mean()
slow = df["close"].ewm(span=50, adjust=False).mean()
entries = (fast > slow) & (fast.shift(1) <= slow.shift(1))

cfg = BacktestConfig(fee_rate=0.001, slippage_bps=5.0, atr_mult=2.5)
_, fixed_stats = run_exit_backtest(df, entries, "fixed", cfg)
_, trail_stats = run_exit_backtest(df, entries, "atr_trailing", cfg)

print(pd.DataFrame([fixed_stats, trail_stats]).to_string(index=False))
