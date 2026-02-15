"""/parts slash command for managing prompt parts on the active profile."""

from discord import Interaction, app_commands
from discord.ext import commands

from harmon.agent.prompts import (
    get_active_profile_name,
    list_available_parts,
    load_profile,
    save_profile,
)


class PartsCog(commands.Cog):
    """Add or remove parts from the active prompt profile."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(
        name="parts", description="Manage parts on your active profile"
    )
    @app_commands.describe(
        action="Action: 'list', 'add <name>', 'remove <name>' (default: list)"
    )
    async def parts(
        self,
        interaction: Interaction,
        action: str = "list",
    ) -> None:
        user_id = str(interaction.user.id)

        if action == "list":
            await self._list(interaction, user_id)
        elif action.startswith("add "):
            name = action.removeprefix("add ").strip()
            await self._add(interaction, user_id, name)
        elif action.startswith("remove "):
            name = action.removeprefix("remove ").strip()
            await self._remove(interaction, user_id, name)
        else:
            await interaction.response.send_message(
                "Unknown action. Use: `list`, `add <name>`, `remove <name>`",
                ephemeral=True,
            )

    async def _list(self, interaction: Interaction, user_id: str) -> None:
        available = list_available_parts(user_id)
        profile_name = get_active_profile_name(user_id)
        profile = load_profile(profile_name, user_id)
        active_set = set(profile.parts)

        lines = []
        for part in available:
            marker = "[x]" if part in active_set else "[ ]"
            lines.append(f"{marker} {part}")

        await interaction.response.send_message(
            f"**Parts** (profile: {profile_name}):\n```\n"
            + "\n".join(lines)
            + "\n```\nUse `/parts add <name>` or `/parts remove <name>`.",
            ephemeral=True,
        )

    async def _add(self, interaction: Interaction, user_id: str, name: str) -> None:
        available = list_available_parts(user_id)
        if name not in available:
            await interaction.response.send_message(
                f"Part '{name}' not found. Available: {', '.join(available)}",
                ephemeral=True,
            )
            return

        profile_name = get_active_profile_name(user_id)
        profile = load_profile(profile_name, user_id)
        if name in profile.parts:
            await interaction.response.send_message(
                f"Part '{name}' is already in profile '{profile_name}'.",
                ephemeral=True,
            )
            return
        profile.parts.append(name)
        save_profile(profile_name, user_id, profile)
        await interaction.response.send_message(
            f"Added **{name}** to profile '{profile_name}'. Takes effect on next session.",
            ephemeral=True,
        )

    async def _remove(self, interaction: Interaction, user_id: str, name: str) -> None:
        profile_name = get_active_profile_name(user_id)
        profile = load_profile(profile_name, user_id)
        if name not in profile.parts:
            await interaction.response.send_message(
                f"Part '{name}' is not in profile '{profile_name}'.",
                ephemeral=True,
            )
            return
        profile.parts.remove(name)
        save_profile(profile_name, user_id, profile)
        await interaction.response.send_message(
            f"Removed **{name}** from profile '{profile_name}'. Takes effect on next session.",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(PartsCog(bot))
