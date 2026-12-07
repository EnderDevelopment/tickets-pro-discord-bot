import json
import logging
import os
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from .storage import store, default_config
from .views import TicketPanelView, TicketControlView, FeedbackView

log = logging.getLogger("tickets")


class TicketBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents, help_command=None)

    async def setup_hook(self):
        self.add_view(TicketPanelView())
        self.add_view(TicketControlView())
        self.add_view(FeedbackView())
        await self.load_extension("src.cogs.panels")
        await self.load_extension("src.cogs.tickets")
        await self.load_extension("src.cogs.config")
        await self.load_extension("src.cogs.stats")
        await self.tree.sync()
        log.info("slash commands synced")

    async def on_ready(self):
        log.info("logged in as %s (%s guilds)", self.user, len(self.guilds))


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    from dotenv import load_dotenv
    load_dotenv()
    token = os.getenv("DISCORD_TOKEN")
    if not token or token == "your_bot_token_here":
        raise SystemExit("Set DISCORD_TOKEN in .env (copy .env.example first).")
    bot = TicketBot()
    bot.run(token)


if __name__ == "__main__":
    main()
