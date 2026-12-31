pip install bitcoinlib

from bitcoinlib.wallets import Wallet
from bitcoinlib.mnemonic import Mnemonic

# 1. Generate a 12-word BIP-39 recovery phrase
passphrase = Mnemonic().generate()
print("SAVE THIS SECURELY (seed phrase):", passphrase)

# 2. Create a local HD wallet (SQLite-backed by bitcoinlib) on testnet
#    Change network='bitcoin' only when ready for real mainnet funds.
w = Wallet.create(
    "AITraderWallet",
    keys=passphrase,
    witness_type="segwit",
    network="testnet",
)

# 3. Get a receiving address to fund
key = w.get_key()
print("Fund this testnet BTC address:", key.address)

# 4. After sending funds, scan the network for updated balance / UTXOs
w.scan()
print("Balance (sats):", w.balance())
print(w.info())

