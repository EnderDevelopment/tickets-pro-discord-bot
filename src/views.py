"""Persistent UI views: ticket panel, in-ticket controls, feedback prompt.

All callbacks are keyed by custom_id so buttons keep working after restarts.
"""
import discord

from .storage import store


async def open_ticket_channel(interaction: discord.Interaction, ticket_type: str) -> None:
    guild = interaction.guild
    cfg = store.guild_config(guild.id)
    tcfg = cfg["types"].get(ticket_type)
    if not tcfg or not tcfg.get("enabled", True):
        return await interaction.response.send_message("This ticket type is disabled.", ephemeral=True)

    # Limit concurrent tickets per user
    max_open = int(cfg.get("max_open_tickets_per_user", 1))
    open_now = store.user_open_tickets(guild.id, interaction.user.id)
    if len(open_now) >= max_open:
        return await interaction.response.send_message(
            f"You already have {len(open_now)} open ticket(s). "
            "Please wait for it to be resolved before opening another.",
            ephemeral=True,
        )

    await interaction.response.defer(ephemeral=True)

    staff_role_id = tcfg.get("staff_role_id") or cfg.get("staff_role_id")
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
        interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
    }
    if staff_role_id:
        role = guild.get_role(int(staff_role_id))
        if role:
            overwrites[role] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            )

    category_id = tcfg.get("category_id") or cfg.get("category_id")
    category = guild.get_channel(int(category_id)) if category_id else None

    name = f"{ticket_type}-{interaction.user.name}"[:100]
    channel = await guild.create_text_channel(name, overwrites=overwrites, category=category)

    ticket = store.create_ticket({
        "guild_id": str(guild.id),
        "user_id": str(interaction.user.id),
        "user_tag": str(interaction.user),
        "channel_id": str(channel.id),
        "type": ticket_type,
        "type_name": tcfg.get("name", ticket_type),
    })

    mention_staff = f"<@&{staff_role_id}>" if staff_role_id else "Staff"
    embed = discord.Embed(
        title=f"Ticket {ticket['id']} — {tcfg.get('name', ticket_type)}",
        description=(
            f"Hello {interaction.user.mention}, welcome to your ticket.\n"
            f"Please describe your issue in as much detail as possible.\n"
            f"A member of {mention_staff} will be with you shortly."
        ),
        color=discord.Color.blurple(),
    )
    embed.set_footer(text=f"Ticket ID: {ticket['id']}")
    await channel.send(embed=embed, view=TicketControlView())

    # Log
    log_ch_id = cfg.get("log_channel_id")
    if log_ch_id:
        log_ch = guild.get_channel(int(log_ch_id))
        if log_ch:
            e2 = discord.Embed(
                title="Ticket Opened",
                description=f"{ticket['id']} by {interaction.user.mention} ({ticket_type}) → {channel.mention}",
                color=discord.Color.green(),
            )
            try:
                await log_ch.send(embed=e2)
            except discord.HTTPException:
                pass

    await interaction.followup.send(f"Your ticket is ready: {channel.mention}", ephemeral=True)


class TicketPanelView(discord.ui.View):
    """Panel with a select menu listing all enabled ticket types."""

    def __init__(self, timeout=None):
        super().__init__(timeout=timeout)
        self.select = TicketTypeSelect()
        self.add_item(self.select)

    async def refresh_for_guild(self, guild_id: int):
        """Update the select options from guild config (call when types change)."""
        cfg = store.guild_config(guild_id)
        opts = [
            discord.SelectOption(label=v.get("name", k), value=k, emoji=v.get("emoji"))
            for k, v in cfg["types"].items() if v.get("enabled", True)
        ]
        if opts:
            self.select.options = opts


class TicketTypeSelect(discord.ui.Select):
    def __init__(self):
        options = [discord.SelectOption(label="Loading…", value="loading")]
        super().__init__(placeholder="Select a ticket type…", options=options, custom_id="tickets:type_select")

    async def callback(self, interaction: discord.Interaction):
        if self.values[0] == "loading":
            return await interaction.response.send_message(
                "This panel is still being configured. Try again shortly.", ephemeral=True
            )
        # Re-resolve options from config so the persisted view is always current
        await open_ticket_channel(interaction, self.values[0])


class TicketControlView(discord.ui.View):
    def __init__(self, timeout=None):
        super().__init__(timeout=timeout)

    @discord.ui.button(label="Claim", style=discord.ButtonStyle.primary, custom_id="tickets:claim")
    async def claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = store.guild_config(interaction.guild_id)
        staff = cfg.get("staff_role_id") or _type_staff(cfg, interaction.channel_id)
        member = interaction.user
        is_staff = staff and any(int(staff) == r.id for r in member.roles)
        if not (is_staff or member.guild_permissions.manage_channels or _is_admin(cfg, member)):
            return await interaction.response.send_message("Staff only.", ephemeral=True)
        ticket = store.get_ticket_by_channel(interaction.channel_id)
        if not ticket:
            return await interaction.response.send_message("Not a ticket channel.", ephemeral=True)
        if ticket.get("claimed_by"):
            return await interaction.response.send_message(
                f"Already claimed by <@{ticket['claimed_by']}>.", ephemeral=True
            )
        store.update_ticket(ticket["id"], claimed_by=str(member.id))
        await interaction.response.send_message(
            f"\U0001f5dd Ticket claimed by {member.mention}. They will handle this ticket.", ephemeral=False
        )

    @discord.ui.button(label="Close", style=discord.ButtonStyle.danger, custom_id="tickets:close")
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button):
        ticket = store.get_ticket_by_channel(interaction.channel_id)
        if not ticket:
            return await interaction.response.send_message("Not a ticket channel.", ephemeral=True)
        cfg = store.guild_config(interaction.guild_id)
        if not (str(interaction.user.id) == ticket["user_id"]
                or _is_admin(cfg, interaction.user)
                or interaction.user.guild_permissions.manage_channels):
            return await interaction.response.send_message("You cannot close this ticket.", ephemeral=True)
        await interaction.response.send_message("Closing ticket — saving transcript…", ephemeral=True)
        cogs_tickets = interaction.client.get_cog("Tickets")
        if cogs_tickets:
            await cogs_tickets.close_ticket(interaction.channel, ticket, interaction.user)


def _type_staff(cfg: dict, channel_id: int):
    ticket = store.get_ticket_by_channel(channel_id)
    if ticket:
        tcfg = cfg["types"].get(ticket["type"], {})
        return tcfg.get("staff_role_id") or cfg.get("staff_role_id")
    return cfg.get("staff_role_id")


def _is_admin(cfg: dict, member: discord.Member) -> bool:
    admin = cfg.get("admin_role_id")
    return bool(admin and any(int(admin) == r.id for r in member.roles))


class FeedbackView(discord.ui.View):
    def __init__(self, timeout=None):
        super().__init__(timeout=timeout)

    @discord.ui.button(label="\u2b50 1", style=discord.ButtonStyle.secondary, custom_id="fb:1")
    async def b1(self, interaction: discord.Interaction, _): await self._rate(interaction, 1)

    @discord.ui.button(label="\u2b50 2", style=discord.ButtonStyle.secondary, custom_id="fb:2")
    async def b2(self, interaction: discord.Interaction, _): await self._rate(interaction, 2)

    @discord.ui.button(label="\u2b50 3", style=discord.ButtonStyle.secondary, custom_id="fb:3")
    async def b3(self, interaction: discord.Interaction, _): await self._rate(interaction, 3)

    @discord.ui.button(label="\u2b50 4", style=discord.ButtonStyle.secondary, custom_id="fb:4")
    async def b4(self, interaction: discord.Interaction, _): await self._rate(interaction, 4)

    @discord.ui.button(label="\u2b50 5", style=discord.ButtonStyle.success, custom_id="fb:5")
    async def b5(self, interaction: discord.Interaction, _): await self._rate(interaction, 5)

    async def _rate(self, interaction: discord.Interaction, rating: int):
        tickets = interaction.client.get_cog("Tickets")
        if tickets:
            await tickets.collect_feedback(interaction, rating)


class FeedbackCommentModal(discord.ui.Modal):
    def __init__(self, rating: int):
        super().__init__(title="Additional feedback (optional)")
        self.rating = rating
        self.comment = discord.ui.TextInput(
            label="Anything we should know?", style=discord.TextStyle.paragraph,
            required=False, max_length=1000,
        )
        self.add_item(self.comment)

    async def on_submit(self, interaction: discord.Interaction):
        tickets = interaction.client.get_cog("Tickets")
        if tickets:
            await tickets.save_feedback(interaction, self.rating, str(self.comment))
