"""Ticket lifecycle: open, claim, close, transcript, feedback collection."""
import asyncio
import logging
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from ..storage import store
from ..transcripts import save_transcript, TranscriptError

log = logging.getLogger("tickets.tickets")


def _stars(n: int) -> str:
    return "\u2b50" * n


class Tickets(commands.Cog):
    """Core ticket logic used by buttons and slash commands."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def close_ticket(self, channel: discord.TextChannel, ticket: dict, closer: discord.Member):
        cfg = store.guild_config(channel.guild.id)
        store.update_ticket(
            ticket["id"], status="closed",
            closed_at=int(datetime.now(timezone.utc).timestamp()),
            closed_by=str(closer.id),
        )

        # 1. Transcript
        path = None
        try:
            path = await save_transcript(channel, ticket, closer.id)
            store.update_ticket(ticket["id"], transcript_saved=True)
        except TranscriptError as e:
            log.error("transcript failed for %s: %s", ticket["id"], e)

        # 2. Feedback DM to the ticket opener
        feedback_sent = False
        opener = channel.guild.get_member(int(ticket["user_id"]))
        if opener:
            fb = discord.Embed(
                title="How was your support experience?",
                description=(
                    f"Ticket {ticket['id']} ({ticket.get('type_name', ticket['type'])}) "
                    f"was closed by {closer.mention}.\nRate your experience from 1 to 5 stars:"
                ),
                color=discord.Color.gold(),
            )
            fb.set_footer(text="Your feedback helps our support teams improve.")
            try:
                from ..views import FeedbackView
                await opener.send(embed=fb, view=FeedbackView())
                feedback_sent = True
            except discord.Forbidden:
                pass  # user has DMs closed

        # 3. Log with transcript file attached
        log_ch_id = cfg.get("log_channel_id")
        if log_ch_id:
            log_ch = channel.guild.get_channel(int(log_ch_id))
            if log_ch:
                e = discord.Embed(
                    title="Ticket Closed",
                    description=(
                        f"{ticket['id']} ({ticket.get('type_name', ticket['type'])}) by "
                        f"<@{ticket['user_id']}>, closed by {closer.mention}\n"
                        f"Transcript: {'saved' if path else 'FAILED'} • "
                        f"Feedback requested: {'yes' if feedback_sent else 'no (DMs closed)'}"
                    ),
                    color=discord.Color.orange(),
                )
                try:
                    if path:
                        await log_ch.send(embed=e, file=discord.File(path))
                    else:
                        await log_ch.send(embed=e)
                except discord.HTTPException:
                    pass

        try:
            await channel.send(embed=discord.Embed(
                title="Ticket Closed",
                description=f"Closed by {closer.mention}. This channel will be deleted in 10 seconds.",
                color=discord.Color.red(),
            ))
        except discord.HTTPException:
            pass
        await asyncio.sleep(10)
        try:
            await channel.delete(reason=f"Ticket {ticket['id']} closed by {closer}")
        except discord.HTTPException:
            pass

    def _latest_unrated(self, user_id: int) -> dict | None:
        uid = str(user_id)
        feedback = store._load("feedback")
        candidates = [
            t for t in store._load("tickets").values()
            if t.get("user_id") == uid and t.get("status") == "closed" and t["id"] not in feedback
        ]
        return max(candidates, key=lambda t: t.get("closed_at", 0)) if candidates else None

    async def collect_feedback(self, interaction: discord.Interaction, rating: int):
        ticket = self._latest_unrated(interaction.user.id)
        if not ticket:
            return await interaction.response.send_message(
                "No recently closed tickets found to rate.", ephemeral=True)
        await interaction.response.send_message(
            f"You rated ticket {ticket['id']} {_stars(rating)} ({rating}/5). Thanks!", ephemeral=True)
        self._store_feedback(ticket, interaction.user.id, rating, "")

    async def save_feedback(self, interaction: discord.Interaction, rating: int, comment: str):
        ticket = self._latest_unrated(interaction.user.id)
        if not ticket:
            return await interaction.response.send_message("Nothing to rate.", ephemeral=True)
        self._store_feedback(ticket, interaction.user.id, rating, comment)
        await interaction.response.send_message(
            f"Thank you! You rated ticket {ticket['id']} {_stars(rating)} ({rating}/5).", ephemeral=True)

    def _store_feedback(self, ticket: dict, user_id: int, rating: int, comment: str):
        store.add_feedback(ticket["id"], user_id, rating, comment)
        cfg = store.guild_config(int(ticket["guild_id"]))
        log_ch_id = cfg.get("log_channel_id")
        if not log_ch_id:
            return
        guild = self.bot.get_guild(int(ticket["guild_id"]))
        log_ch = guild.get_channel(int(log_ch_id)) if guild else None
        if not log_ch:
            return
        e = discord.Embed(
            title="Feedback Received",
            description=(
                f"Ticket {ticket['id']} ({ticket.get('type_name', ticket['type'])})\n"
                f"Rating: {_stars(rating)} ({rating}/5)\n"
                + (f"Comment: {comment[:900]}" if comment else "No comment.")
            ),
            color=discord.Color.gold(),
        )
        try:
            self.bot.loop.create_task(log_ch.send(embed=e))
        except Exception:
            pass


class TicketCommands(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    def _cfg_admin(self, guild_id: int, member: discord.Member) -> bool:
        cfg = store.guild_config(guild_id)
        admin = cfg.get("admin_role_id")
        return bool(admin and any(int(admin) == r.id for r in member.roles)) \
            or member.guild_permissions.manage_channels

    @app_commands.command(name="close", description="Close the ticket in the current channel")
    async def close(self, interaction: discord.Interaction):
        ticket = store.get_ticket_by_channel(interaction.channel_id)
        if not ticket:
            return await interaction.response.send_message("Not a ticket channel.", ephemeral=True)
        if not (str(interaction.user.id) == ticket["user_id"]
                or self._cfg_admin(interaction.guild_id, interaction.user)):
            return await interaction.response.send_message("You cannot close this ticket.", ephemeral=True)
        await interaction.response.send_message("Closing ticket — saving transcript…", ephemeral=True)
        await self.bot.get_cog("Tickets").close_ticket(interaction.channel, ticket, interaction.user)

    @app_commands.command(name="add", description="Add a user to this ticket")
    async def add(self, interaction: discord.Interaction, user: discord.Member):
        ticket = store.get_ticket_by_channel(interaction.channel_id)
        if not ticket:
            return await interaction.response.send_message("Not a ticket channel.", ephemeral=True)
        await interaction.channel.set_permissions(
            user, view_channel=True, send_messages=True, read_message_history=True)
        parts = list(ticket.get("participants") or [])
        if str(user.id) not in parts:
            parts.append(str(user.id))
            store.update_ticket(ticket["id"], participants=parts)
        await interaction.response.send_message(f"{user.mention} added to the ticket \u2705")

    @app_commands.command(name="remove", description="Remove a user from this ticket")
    async def remove(self, interaction: discord.Interaction, user: discord.Member):
        ticket = store.get_ticket_by_channel(interaction.channel_id)
        if not ticket:
            return await interaction.response.send_message("Not a ticket channel.", ephemeral=True)
        if str(user.id) == ticket["user_id"]:
            return await interaction.response.send_message("Cannot remove the ticket opener.", ephemeral=True)
        await interaction.channel.set_permissions(user, overwrite=None)
        parts = [p for p in (ticket.get("participants") or []) if p != str(user.id)]
        store.update_ticket(ticket["id"], participants=parts)
        await interaction.response.send_message(f"{user.mention} removed from the ticket \u2705")

    @app_commands.command(name="priority", description="Set ticket priority (staff only)")
    @app_commands.choices(level=[
        app_commands.Choice(name="Low", value="low"),
        app_commands.Choice(name="Normal", value="normal"),
        app_commands.Choice(name="High", value="high"),
        app_commands.Choice(name="Urgent", value="urgent"),
    ])
    async def priority(self, interaction: discord.Interaction,
                       level: app_commands.Choice[str]):
        ticket = store.get_ticket_by_channel(interaction.channel_id)
        if not ticket:
            return await interaction.response.send_message("Not a ticket channel.", ephemeral=True)
        cfg = store.guild_config(interaction.guild_id)
        tcfg = cfg["types"].get(ticket["type"], {})
        staff = tcfg.get("staff_role_id") or cfg.get("staff_role_id")
        is_staff = staff and any(int(staff) == r.id for r in interaction.user.roles)
        if not (is_staff or self._cfg_admin(interaction.guild_id, interaction.user)):
            return await interaction.response.send_message("Staff only.", ephemeral=True)
        store.update_ticket(ticket["id"], priority=level.value)
        await interaction.response.send_message(f"Priority set to **{level.value}**.")


async def setup(bot: commands.Bot):
    await bot.add_cog(Tickets(bot))
    await bot.add_cog(TicketCommands(bot))
