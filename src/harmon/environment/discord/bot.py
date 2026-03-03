"""Discord bot that loads cogs as extensions."""

import logging

import discord
from discord.ext import commands

logger = logging.getLogger(__name__)

EXTENSIONS = [
    "harmon.environment.discord.cogs.agent",
    "harmon.environment.discord.cogs.profile",
    "harmon.environment.discord.cogs.sessions",
    "harmon.environment.discord.cogs.parts",
]


class HarmonBot(commands.Bot):
    """Discord bot that routes DMs to agent sessions."""

    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        intents.dm_messages = True
        intents.typing = True
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self) -> None:
        for ext in EXTENSIONS:
            await self.load_extension(ext)
        await self.tree.sync()
        logger.info("Extensions loaded, slash commands synced")


def create_bot() -> HarmonBot:
    """Create and return a configured bot instance."""
    return HarmonBot()
