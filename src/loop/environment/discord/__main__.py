"""Entry point for the Discord coaching bot.

Usage:
    uv run python -m loop.environment.discord
"""

import logging

from loop.agent.config import settings
from loop.environment.discord.bot import create_bot

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


def main() -> None:
    bot = create_bot()
    bot.run(settings.discord_bot_token, log_handler=None)


if __name__ == "__main__":
    main()
