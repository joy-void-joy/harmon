"""/profile slash command for managing prompt profiles."""

from discord import Interaction, app_commands
from discord.ext import commands

from harmon.agent.models import PromptProfile
from harmon.agent.prompts import (
    get_active_profile_name,
    list_profiles,
    load_profile,
    save_profile,
    set_active_profile_name,
)


class ProfileCog(commands.Cog):
    """Manage prompt profiles (named collections of parts)."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="profile", description="Manage prompt profiles")
    @app_commands.describe(
        action="Action: 'list', 'switch <name>', 'create <name>', 'delete <name>' (default: show current)"
    )
    async def profile(
        self,
        interaction: Interaction,
        action: str = "",
    ) -> None:
        user_id = str(interaction.user.id)

        if not action or action == "show":
            await self._show(interaction, user_id)
        elif action == "list":
            await self._list(interaction, user_id)
        elif action.startswith("switch "):
            name = action.removeprefix("switch ").strip()
            await self._switch(interaction, user_id, name)
        elif action.startswith("create "):
            name = action.removeprefix("create ").strip()
            await self._create(interaction, user_id, name)
        elif action.startswith("delete "):
            name = action.removeprefix("delete ").strip()
            await self._delete(interaction, user_id, name)
        else:
            await interaction.response.send_message(
                "Unknown action. Use: `list`, `switch <name>`, `create <name>`, `delete <name>`",
                ephemeral=True,
            )

    async def _show(self, interaction: Interaction, user_id: str) -> None:
        active = get_active_profile_name(user_id)
        profile = load_profile(active, user_id)
        parts_list = ", ".join(profile.parts) if profile.parts else "(none)"
        await interaction.response.send_message(
            f"**Active profile:** {active}\n**Parts:** {parts_list}\n\n"
            f"Use `/profile list` to see all profiles.",
            ephemeral=True,
        )

    async def _list(self, interaction: Interaction, user_id: str) -> None:
        active = get_active_profile_name(user_id)
        names = list_profiles(user_id)
        if not names:
            await interaction.response.send_message(
                "No profiles found.", ephemeral=True
            )
            return
        lines = [f"{'> ' if n == active else '  '}{n}" for n in names]
        await interaction.response.send_message(
            "**Profiles** (> = active):\n```\n" + "\n".join(lines) + "\n```",
            ephemeral=True,
        )

    async def _switch(self, interaction: Interaction, user_id: str, name: str) -> None:
        available = list_profiles(user_id)
        if name not in available:
            await interaction.response.send_message(
                f"Profile '{name}' not found. Available: {', '.join(available)}",
                ephemeral=True,
            )
            return
        set_active_profile_name(user_id, name)
        profile = load_profile(name, user_id)
        parts_list = ", ".join(profile.parts) if profile.parts else "(none)"
        await interaction.response.send_message(
            f"Switched to **{name}**. Parts: {parts_list}\n"
            f"Takes effect on next session.",
            ephemeral=True,
        )

    async def _create(self, interaction: Interaction, user_id: str, name: str) -> None:
        existing = list_profiles(user_id)
        if name in existing:
            await interaction.response.send_message(
                f"Profile '{name}' already exists.", ephemeral=True
            )
            return
        active = get_active_profile_name(user_id)
        current = load_profile(active, user_id)
        new_profile = PromptProfile(parts=list(current.parts))
        save_profile(name, user_id, new_profile)
        await interaction.response.send_message(
            f"Created profile **{name}** (copied from {active}). "
            f"Use `/profile switch {name}` to activate.",
            ephemeral=True,
        )

    async def _delete(self, interaction: Interaction, user_id: str, name: str) -> None:
        if name == "default":
            await interaction.response.send_message(
                "Cannot delete the default profile.", ephemeral=True
            )
            return
        from harmon.agent.prompts import _user_profiles_dir

        path = _user_profiles_dir(user_id) / f"{name}.json"
        if not path.exists():
            await interaction.response.send_message(
                f"Profile '{name}' not found or is a shared template.",
                ephemeral=True,
            )
            return
        path.unlink()
        active = get_active_profile_name(user_id)
        if active == name:
            set_active_profile_name(user_id, "default")
        await interaction.response.send_message(
            f"Deleted profile **{name}**.", ephemeral=True
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ProfileCog(bot))
