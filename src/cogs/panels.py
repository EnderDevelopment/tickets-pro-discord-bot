"""Panel creation and management: one panel per ticket-type group, per guild."""
import discord
from discord import app_commands
from discord.ext import commands

from ..storage import store
from ..views import TicketPanelView


class Panels(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="panel", description="Post a ticket panel in this channel")
    @app_commands.describe(title="Panel title", description="Text shown under the title")
    async def panel(self, interaction: discord.Interaction, title: str = "Support Center",
                    description: str = "Pick a category below to open a ticket. Our team will help you shortly."):
        cfg = store.guild_config(interaction.guild_id)
        member = interaction.user
        admin = cfg.get("admin_role_id")
        if not (member.guild_permissions.manage_guild
                or (admin and any(int(admin) == r.id for r in member.roles))):
            return await interaction.response.send_message(
                "You need **Manage Server** or the admin role to post panels.", ephemeral=True)

        view = TicketPanelView()
        await view.refresh_for_guild(interaction.guild_id)
        if not view.select.options:
            return await interaction.response.send_message(
                "No ticket types are enabled. Enable some with `/config set` first.", ephemeral=True)

        embed = discord.Embed(
            title=title, description=description, color=discord.Color.blurple())
        embed.set_footer(text="Select a category from the menu below to open a ticket.")
        msg = await interaction.channel.send(embed=embed, view=view)
        store.register_panel_message(msg.id, interaction.guild_id)
        await interaction.response.send_message("Panel posted \u2705", ephemeral=True)

    @app_commands.command(name="panel-refresh", description="Update every ticket panel in this server with current settings")
    async def panel_refresh(self, interaction: discord.Interaction):
        cfg = store.guild_config(interaction.guild_id)
        member = interaction.user
        admin = cfg.get("admin_role_id")
        if not (member.guild_permissions.manage_guild
                or (admin and any(int(admin) == r.id for r in member.roles))):
            return await interaction.response.send_message("Missing permission.", ephemeral=True)

        db = store._load("panel_messages")
        updated = 0
        for mid, info in db.items():
            if info["guild_id"] != str(interaction.guild_id):
                continue
            for ch in interaction.guild.text_channels:
                try:
                    msg = discord.utils.get(
                        self.bot.cached_messages, id=int(mid)) or await ch.fetch_message(int(mid))
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    continue
                if msg.author.id != self.bot.user.id:
                    continue
                view = TicketPanelView()
                await view.refresh_for_guild(interaction.guild_id)
                try:
                    await msg.edit(view=view)
                    updated += 1
                except discord.HTTPException:
                    pass
                break
        await interaction.response.send_message(f"Refreshed {updated} panel(s).", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Panels(bot))
