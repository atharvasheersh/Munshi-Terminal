"""Console entry point."""

import argparse
import logging
from pathlib import Path

from dotenv import load_dotenv

from .commands import parse


def main():
    parser = argparse.ArgumentParser(description="Munshi Terminal")
    parser.add_argument("command", nargs="*", help="starting command, e.g. NVDA GP")
    args = parser.parse_args()
    try:
        initial = parse(" ".join(args.command) or "NVDA GP")
    except ValueError as exc:
        parser.error(str(exc))
    load_dotenv(Path.cwd() / ".env")
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    from .app import Terminal

    Terminal(initial, auto_login=True).run()


if __name__ == "__main__":
    main()
