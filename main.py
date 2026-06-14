"""
Entry point for the Crypto Security Analyzer Bot.
Loads config, then delegates to bot.py.
"""

import config  # loads .env and validates secrets

config.validate()

# Import main after config is loaded so all modules pick up the env vars
from bot import main  # noqa: E402

if __name__ == "__main__":
    main()
