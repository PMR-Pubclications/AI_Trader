import argparse
from scripts.deploy.api import annon_trade_check


def main() -> None:
    parser = argparse.ArgumentParser(description="Annon crypto trader entry point")
    parser.add_argument("--symbol", default="BTC-USD")
    parser.add_argument("--score", type=float, default=0.0)
    parser.add_argument("--volatility", type=float, default=0.02)
    args = parser.parse_args()

    result = annon_trade_check(args.symbol, args.score, args.volatility)
    print(result)


if __name__ == "__main__":
    main()
