"""Stats and exclusive features: staff leaderboards, ratings, ticket search."""
import discord
from discord import app_commands
from discord.ext import commands

from ..storage import store


class Stats(commands.Cog):
    group = app_commands.Group(name="tickets", description="Ticket system commands")

    @group.command(name="stats", description="Ticket statistics for this server")
    async def stats(self, interaction: discord.Interaction):
        tickets = store.guild_tickets(interaction.guild_id)
        if not tickets:
            return await interaction.response.send_message("No tickets yet.", ephemeral=True)
        total = len(tickets)
        open_ = sum(1 for t in tickets if t["status"] == "open")
        closed = total - open_
        by_type: dict[str, int] = {}
        for t in tickets:
            by_type[t["type"]] = by_type.get(t["type"], 0) + 1
        trans = sum(1 for t in tickets if t.get("transcript_saved"))

        # Feedback summary
        fb = store.guild_feedback(interaction.guild_id)
        avg = sum(f["rating"] for f in fb) / len(fb) if fb else None

        e = discord.Embed(title="Ticket Statistics", color=discord.Color.blurple())
        e.add_field(name="Total", value=str(total), inline=True)
        e.add_field(name="Open", value=str(open_), inline=True)
        e.add_field(name="Closed", value=str(closed), inline=True)
        e.add_field(name="Transcripts saved", value=f"{trans}/{closed}", inline=True)
        e.add_field(name="Feedback responses", value=str(len(fb)), inline=True)
        e.add_field(name="Average rating",
                    value=f"{avg:.1f}/5" if avg is not None else "no ratings yet", inline=True)
        e.add_field(name="By type", value="\n".join(f"{k}: {v}" for k, v in sorted(by_type.items())) or "—")
        await interaction.response.send_message(embed=e)

    @group.command(name="leaderboard", description="Staff leaderboard by handled tickets and rating")
    async def leaderboard(self, interaction: discord.Interaction):
        tickets = [t for t in store.guild_tickets(interaction.guild_id) if t.get("closed_by")]
        if not tickets:
            return await interaction.response.send_message("No closed tickets yet.", ephemeral=True)
        counts: dict[str, int] = {}
        for t in tickets:
            counts[t["closed_by"]] = counts.get(t["closed_by"], 0) + 1
        fb = store.guild_feedback(interaction.guild_id)
        lines = []
        for uid, n in sorted(counts.items(), key=lambda x: -x[1])[:10]:
            ratings = [f["rating"] for f in fb
                       if f.get("ticket_id") and store._load("tickets").get(f["ticket_id"], {}).get("closed_by") == uid]
            avg = f"{sum(ratings)/len(ratings):.1f}\u2b50" if ratings else "no ratings"
            lines.append(f"<@{uid}> — {n} tickets — {avg}")
        await interaction.response.send_message(
            embed=discord.Embed(title="Staff Leaderboard",
                                description="\n".join(lines), color=discord.Color.gold()))

    @group.command(name="search", description="Search tickets by ID or username (exclusive feature)")
    @app_commands.describe(query="Ticket ID (T-XXXXXX) or username")
    async def search(self, interaction: discord.Interaction):
        cfg = store.guild_config(interaction.guild_id)
        admin = cfg.get("admin_role_id")
        if not (interaction.user.guild_permissions.manage_channels
                or (admin and any(int(admin) == r.id for r in interaction.user.roles))):
            return await interaction.response.send_message("Staff only.", ephemeral=True)
        q = interaction.options["query"].value.lower()
        results = [t for t in store.guild_tickets(interaction.guild_id)
                   if q in t["id"].lower() or q in t.get("user_tag", "").lower()][:5]
        if not results:
            return await interaction.response.send_message("No matches.", ephemeral=True)
        lines = []
        for t in results:
            lines.append(
                f"`{t['id']}` — {t.get('type_name', t['type'])} — {t.get('user_tag')} — "
                f"{t['status']}" + (f" — <#{t['channel_id']}>" if t["status"] == "open" else "")
            )
        await interaction.response.send_message("\n".join(lines), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Stats(bot))
