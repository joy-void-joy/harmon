"""Discord bot for coaching conversations.

Handles:
- DM message routing to the coaching agent
- /profile command for system prompt customization
- /session command for session management
"""

import logging
from datetime import datetime

import discord
from discord import app_commands

from harmon.agent.core import AgentSession
from harmon.agent.models import Conversation, Message
from harmon.environment.discord.storage import (
    create_session,
    get_or_create_active_session,
    get_or_create_profile,
    list_sessions,
    load_conversation,
    save_conversation,
    save_profile,
    set_active_session,
)

logger = logging.getLogger(__name__)


class CoachingBot(discord.Client):
    """Discord bot that provides coaching through DMs."""

    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        intents.dm_messages = True
        super().__init__(intents=intents)

        self.tree = app_commands.CommandTree(self)
        self._sessions: dict[str, AgentSession] = {}
        self._setup_commands()

    def _setup_commands(self) -> None:
        """Register slash commands."""

        @self.tree.command(
            name="profile", description="View or update your coaching profile"
        )
        @app_commands.describe(
            system_prompt="Custom system prompt (leave empty to view current)"
        )
        async def profile_cmd(
            interaction: discord.Interaction,
            system_prompt: str | None = None,
        ) -> None:
            await self._handle_profile(interaction, system_prompt)

        @self.tree.command(name="session", description="Manage coaching sessions")
        @app_commands.describe(
            action="Action to take: 'new', 'list', or a session ID to switch to"
        )
        async def session_cmd(
            interaction: discord.Interaction,
            action: str = "list",
        ) -> None:
            await self._handle_session(interaction, action)

    async def setup_hook(self) -> None:
        """Sync slash commands when bot starts."""
        await self.tree.sync()
        logger.info("Slash commands synced")

    async def on_ready(self) -> None:
        assert self.user is not None
        logger.info("Bot ready as %s (id: %s)", self.user.name, self.user.id)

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

    async def _handle_profile(
        self,
        interaction: discord.Interaction,
        system_prompt: str | None,
    ) -> None:
        """Handle /profile command."""
        user_id = str(interaction.user.id)
        profile = get_or_create_profile(user_id, interaction.user.display_name)

        if system_prompt is None:
            current = profile.system_prompt_override or "(default active listening)"
            await interaction.response.send_message(
                f"**Your profile**\n"
                f"Name: {profile.display_name}\n"
                f"System prompt: {current}\n\n"
                f"Use `/profile system_prompt:your prompt here` to customize.",
                ephemeral=True,
            )
        else:
            profile.system_prompt_override = (
                system_prompt if system_prompt.strip() else None
            )
            save_profile(profile)
            await interaction.response.send_message(
                "Profile updated."
                if system_prompt.strip()
                else "System prompt reset to default.",
                ephemeral=True,
            )

    async def _handle_session(
        self,
        interaction: discord.Interaction,
        action: str,
    ) -> None:
        """Handle /session command."""
        user_id = str(interaction.user.id)

        if action == "new":
            # End existing agent session
            if user_id in self._sessions:
                del self._sessions[user_id]

            conversation = create_session(user_id)
            set_active_session(user_id, conversation.session_id)
            await interaction.response.send_message(
                f"New session created: `{conversation.session_id}`",
                ephemeral=True,
            )

        elif action == "list":
            sessions = list_sessions(user_id)
            if not sessions:
                await interaction.response.send_message(
                    "No sessions yet. Send me a message to start one!",
                    ephemeral=True,
                )
                return

            from harmon.environment.discord.storage import get_active_session

            active = get_active_session(user_id)
            lines = []
            for sid in sessions[:10]:
                marker = " **(active)**" if sid == active else ""
                conv = load_conversation(user_id, sid)
                count = len(conv.messages) if conv else 0
                lines.append(f"- `{sid}` ({count} messages){marker}")

            await interaction.response.send_message(
                "**Your sessions:**\n"
                + "\n".join(lines)
                + "\n\nUse `/session action:<session_id>` to switch.",
                ephemeral=True,
            )

        else:
            conversation = load_conversation(user_id, action)
            if conversation is None:
                await interaction.response.send_message(
                    f"Session `{action}` not found.",
                    ephemeral=True,
                )
            else:
                # End existing agent session
                if user_id in self._sessions:
                    del self._sessions[user_id]

                set_active_session(user_id, action)
                await interaction.response.send_message(
                    f"Switched to session `{action}` ({len(conversation.messages)} messages).",
                    ephemeral=True,
                )


def create_bot() -> CoachingBot:
    """Create and return a configured bot instance."""
    return CoachingBot()
