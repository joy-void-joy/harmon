"""DM message routing and agent session lifecycle."""

import logging
from datetime import datetime

import discord
from discord.ext import commands

from harmon.agent.core import AgentSession
from harmon.agent.models import Conversation, Message
from harmon.environment.discord.storage import (
    get_or_create_active_session,
    get_or_create_profile,
    save_conversation,
)

logger = logging.getLogger(__name__)


class AgentCog(commands.Cog):
    """Routes DMs to agent sessions."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._sessions: dict[str, AgentSession] = {}

    def invalidate_session(self, user_id: str) -> None:
        """Remove a cached session so the next message creates a fresh one."""
        self._sessions.pop(user_id, None)

    async def _get_or_create_session(
        self,
        user_id: str,
        display_name: str,
        channel: discord.DMChannel,
    ) -> AgentSession:
        """Get the user's active AgentSession, creating one if needed."""
        if user_id in self._sessions:
            return self._sessions[user_id]

        profile = get_or_create_profile(user_id, display_name)
        conversation = get_or_create_active_session(user_id)

        async def on_send(text: str) -> None:
            await channel.send(text)

        async def on_persist(messages: list[Message]) -> None:
            conv = Conversation(
                session_id=conversation.session_id,
                user_id=user_id,
                messages=messages,
                created_at=conversation.created_at,
                updated_at=datetime.now().isoformat(),
            )
            save_conversation(conv)

        session = await AgentSession.create(
            user_id=user_id,
            session_id=conversation.session_id,
            profile=profile,
            on_send=on_send,
            on_persist=on_persist,
        )
        self._sessions[user_id] = session
        return session

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        assert self.bot.user is not None
        logger.info("Bot ready as %s (id: %s)", self.bot.user.name, self.bot.user.id)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        """Handle incoming DMs."""
        if message.author.bot:
            return
        if not isinstance(message.channel, discord.DMChannel):
            return

        user_id = str(message.author.id)
        display_name = message.author.display_name
        channel = message.channel

        session = await self._get_or_create_session(user_id, display_name, channel)
        await session.send_message(message.content)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AgentCog(bot))
