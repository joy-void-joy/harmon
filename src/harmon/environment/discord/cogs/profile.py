"""/profile slash command for viewing and updating user profiles."""

from discord import Interaction, app_commands
from discord.ext import commands

from harmon.environment.discord.storage import (
    get_or_create_profile,
    save_profile,
)


class ProfileCog(commands.Cog):
    """View or update profile settings."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="profile", description="View or update your profile")
    @app_commands.describe(
        system_prompt="Custom system prompt (leave empty to view current)"
    )
    async def profile(
        self,
        interaction: Interaction,
        system_prompt: str | None = None,
    ) -> None:
        user_id = str(interaction.user.id)
        user_profile = get_or_create_profile(user_id, interaction.user.display_name)

        if system_prompt is None:
            current = user_profile.system_prompt_override or (
                "(default active listening)"
            )
            await interaction.response.send_message(
                f"**Your profile**\n"
                f"Name: {user_profile.display_name}\n"
                f"System prompt: {current}\n\n"
                f"Use `/profile system_prompt:your prompt here` to customize.",
                ephemeral=True,
            )
        else:
            user_profile.system_prompt_override = (
                system_prompt if system_prompt.strip() else None
            )
            save_profile(user_profile)
            await interaction.response.send_message(
                "Profile updated."
                if system_prompt.strip()
                else "System prompt reset to default.",
                ephemeral=True,
            )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ProfileCog(bot))
