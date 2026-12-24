import os
from engine.chain_adapters import MempoolWatcher, BitcoinCoreRPCAdapter

network = os.getenv("BTC_NETWORK", "signet")
cold_addr = os.environ["BTC_COLD_VAULT_ADDRESS"]

watcher = MempoolWatcher(network=network)
print("Fees (sat/vB):", watcher.get_recommended_fees())
print("Cold vault (watch-only):", watcher.get_address_balance_btc(cold_addr))

rpc_url = os.getenv("BTC_RPC_URL")
if rpc_url:
    rpc = BitcoinCoreRPCAdapter(
        rpc_url=rpc_url,
        rpc_user=os.environ["BTC_RPC_USER"],
        rpc_password=os.environ["BTC_RPC_PASS"],
        wallet_name=os.getenv("BTC_RPC_WALLET", "hot"),
    )
    info = rpc.call("getblockchaininfo")
    print("Chain:", info["chain"], "Blocks:", info["blocks"], "Hot BTC:", rpc.get_balance("BTC"))
