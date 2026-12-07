"""Per-guild configuration via slash commands, including per-type staff teams."""
import discord
from discord import app_commands
from discord.ext import commands

from ..storage import store


def is_admin():
    async def predicate(interaction: discord.Interaction) -> bool:
        member = interaction.user
        if member.guild_permissions.manage_guild or member.guild_permissions.administrator:
            return True
        cfg = store.guild_config(interaction.guild_id)
        admin = cfg.get("admin_role_id")
        return bool(admin and any(int(admin) == r.id for r in member.roles))
    return app_commands.check(predicate)


def channel_of(interaction: discord.Interaction, cid) -> str | None:
    return cid


class ConfigCog(commands.Cog):
    group = app_commands.Group(name="config", description="Configure the ticket system")

    @group.command(name="set-roles", description="Set global staff and admin roles")
    @app_commands.describe(staff_role="Role allowed to claim/handle tickets",
                           admin_role="Role allowed to change bot settings")
    @is_admin()
    async def set_roles(self, interaction: discord.Interaction,
                        staff_role: discord.Role, admin_role: discord.Role):
        cfg = store.guild_config(interaction.guild_id)
        cfg["staff_role_id"] = str(staff_role.id)
        cfg["admin_role_id"] = str(admin_role.id)
        store.set_guild_config(interaction.guild_id, cfg)
        await interaction.response.send_message(
            f"Staff role: {staff_role.mention}\nAdmin role: {admin_role.mention}", ephemeral=True)

    @group.command(name="set-channels", description="Set ticket category, transcript and log channels")
    @app_commands.describe(category="Category for ticket channels",
                           transcript_channel="Where transcript files are posted",
                           log_channel="Where open/close/feedback events are logged")
    @is_admin()
    async def set_channels(self, interaction: discord.Interaction,
                           category: discord.CategoryChannel = None,
                           transcript_channel: discord.TextChannel = None,
                           log_channel: discord.TextChannel = None):
        cfg = store.guild_config(interaction.guild_id)
        if category:
            cfg["category_id"] = str(category.id)
        if transcript_channel:
            cfg["transcript_channel_id"] = str(transcript_channel.id)
        if log_channel:
            cfg["log_channel_id"] = str(log_channel.id)
        store.set_guild_config(interaction.guild_id, cfg)
        await interaction.response.send_message(
            "Configuration saved \u2705 Use `/config show` to review.", ephemeral=True)

    @group.command(name="set-type", description="Configure a ticket type: separate staff team and category")
    @app_commands.describe(
        key="Type key (support, billing, report, or a new custom key)",
        name="Display name shown on the panel",
        staff_role="Dedicated staff team for this ticket type",
        category="Dedicated category for this ticket type",
        emoji="Panel emoji",
        enabled="Enable or disable this type")
    @app_commands.choices(key=[
        app_commands.Choice(name="support", value="support"),
        app_commands.Choice(name="billing", value="billing"),
        app_commands.Choice(name="report", value="report"),
        app_commands.Choice(name="technical", value="technical"),
        app_commands.Choice(name="appeal", value="appeal"),
    ])
    @is_admin()
    async def set_type(self, interaction: discord.Interaction, key: app_commands.Choice[str],
                       name: str = None, staff_role: discord.Role = None,
                       category: discord.CategoryChannel = None,
                       emoji: str = None, enabled: bool = None):
        cfg = store.guild_config(interaction.guild_id)
        tcfg = cfg["types"].setdefault(key.value, {
            "name": key.value.title(), "staff_role_id": None,
            "category_id": None, "emoji": "\U0001f39f", "enabled": True,
        })
        if name:
            tcfg["name"] = name
        if staff_role:
            tcfg["staff_role_id"] = str(staff_role.id)
        if category:
            tcfg["category_id"] = str(category.id)
        if emoji:
            tcfg["emoji"] = emoji
        if enabled is not None:
            tcfg["enabled"] = enabled
        store.set_guild_config(interaction.guild_id, cfg)
        await interaction.response.send_message(
            f"Ticket type **{key.value}** updated. Use `/panel` or `/panel-refresh` to update panels.",
            ephemeral=True)

    @group.command(name="limits", description="Set max open tickets per user")
    @is_admin()
    async def limits(self, interaction: discord.Interaction, max_open: int):
        if not 1 <= max_open <= 10:
            return await interaction.response.send_message("Must be 1–10.", ephemeral=True)
        cfg = store.guild_config(interaction.guild_id)
        cfg["max_open_tickets_per_user"] = max_open
        store.set_guild_config(interaction.guild_id, cfg)
        await interaction.response.send_message("Limit saved \u2705", ephemeral=True)

    @group.command(name="show", description="Show the current ticket configuration")
    @is_admin()
    async def show(self, interaction: discord.Interaction):
        cfg = store.guild_config(interaction.guild_id)
        lines = [
            f"Staff role: {'<@&' + cfg['staff_role_id'] + '>' if cfg.get('staff_role_id') else 'not set'}",
            f"Admin role: {'<@&' + cfg['admin_role_id'] + '>' if cfg.get('admin_role_id') else 'not set'}",
            f"Category: {'<#' + cfg['category_id'] + '>' if cfg.get('category_id') else 'not set'}",
            f"Transcript channel: {'<#' + cfg['transcript_channel_id'] + '>' if cfg.get('transcript_channel_id') else 'not set'}",
            f"Log channel: {'<#' + cfg['log_channel_id'] + '>' if cfg.get('log_channel_id') else 'not set'}",
            f"Max open tickets per user: {cfg.get('max_open_tickets_per_user', 1)}",
            "",
            "**Ticket types:**",
        ]
        for k, v in cfg["types"].items():
            team = ' / '.join(x for x in [v.get('staff_role_id'), v.get('category_id')] if x)
            lines.append(
                f"{v.get('emoji', '')} `{k}` — {v.get('name')} — "
                f"{'enabled' if v.get('enabled', True) else 'disabled'}"
                + (f" — team/category: <@&{v['staff_role_id']}>" if v.get('staff_role_id') else "")
                + (f" <#{v['category_id']}>" if v.get('category_id') else (f" ({team})" if team else ""))
            )
        await interaction.response.send_message("\n".join(lines), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(ConfigCog(bot))
