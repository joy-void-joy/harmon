"""/session slash command for managing sessions."""

from discord import Interaction, app_commands
from discord.ext import commands

from harmon.environment.discord.cogs.agent import AgentCog
from harmon.environment.discord.storage import (
    create_session,
    get_active_session,
    list_sessions,
    load_conversation,
    set_active_session,
)


class SessionCog(commands.Cog):
    """Create, list, and switch between sessions."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="session", description="Manage sessions")
    @app_commands.describe(
        action="Action to take: 'new', 'list', or a session ID to switch to"
    )
    async def session(
        self,
        interaction: Interaction,
        action: str = "list",
    ) -> None:
        user_id = str(interaction.user.id)

        if action == "new":
            await self._new_session(interaction, user_id)
        elif action == "list":
            await self._list_sessions(interaction, user_id)
        else:
            await self._switch_session(interaction, user_id, action)

    async def _new_session(self, interaction: Interaction, user_id: str) -> None:
        agent_cog: AgentCog | None = self.bot.get_cog("AgentCog")  # type: ignore[assignment]
        if agent_cog is not None:
            agent_cog.invalidate_session(user_id)

        conversation = create_session(user_id)
        set_active_session(user_id, conversation.session_id)
        await interaction.response.send_message(
            f"New session created: `{conversation.session_id}`",
            ephemeral=True,
        )

    async def _list_sessions(self, interaction: Interaction, user_id: str) -> None:
        sessions = list_sessions(user_id)
        if not sessions:
            await interaction.response.send_message(
                "No sessions yet. Send me a message to start one!",
                ephemeral=True,
            )
            return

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

    async def _switch_session(
        self, interaction: Interaction, user_id: str, session_id: str
    ) -> None:
        conversation = load_conversation(user_id, session_id)
        if conversation is None:
            await interaction.response.send_message(
                f"Session `{session_id}` not found.",
                ephemeral=True,
            )
            return

        agent_cog: AgentCog | None = self.bot.get_cog("AgentCog")  # type: ignore[assignment]
        if agent_cog is not None:
            agent_cog.invalidate_session(user_id)

        set_active_session(user_id, session_id)
        await interaction.response.send_message(
            f"Switched to session `{session_id}` ({len(conversation.messages)} messages).",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(SessionCog(bot))
