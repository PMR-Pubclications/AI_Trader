# AI_Trader

AI_Trader is a Python trading proposal and reporting service. It defaults to
paper/shadow operation; this project does not enable live trading by default.

## Install and run

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python main.py --symbol BTC-USD --score 0.6 --volatility 0.02
```

The CLI loads `config/config.yaml` relative to the repository, so it works
when invoked from another working directory. Run the tests with
`python -m unittest discover -s tests -v`.

## Safety

- Scheduled EOD and mining workflows create dry-run reports using sample
  inputs. They do not require wallet secrets and do not send transactions.
- A wallet is required when a caller explicitly requests a non-dry-run sweep
  or mining allocation.
- Live trade dispatch is disabled unless `LIVE_TRADING_ENABLED=true`, and
  exchange webhooks must be HTTPS hosts explicitly listed in
  `EXCHANGE_ORDER_ALLOWED_HOSTS`.
- Trust-Shell handshakes require HTTPS hosts listed in
  `TRUST_SHELL_ALLOWED_HOSTS`.
- Engineer's defense guard is vendored as `engineer_defense.py` so the
  defensive bridge is available in this standalone repository.

Configure real wallet credentials only in the `trading` Actions environment
after reviewing the workflows. Never use sample inputs as production account
data.
