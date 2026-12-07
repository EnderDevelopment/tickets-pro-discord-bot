import os
import json
import time
import random
import string
import logging
from typing import Any, Optional

log = logging.getLogger("tickets.db")

# Simple file-backed JSON storage with atomic writes.
# Reliable enough for small/medium deployments; swap for a real DB at scale.

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
os.makedirs(DATA_DIR, exist_ok=True)

_FILES = {
    "tickets": "tickets.json",
    "config": "config.json",
    "feedback": "feedback.json",
    "panel_messages": "panel_messages.json",
}


def _path(name: str) -> str:
    return os.path.join(DATA_DIR, _FILES[name])


class Store:
    def __init__(self):
        self._cache: dict[str, dict] = {}
        self._dirty: set[str] = set()
        self._last_flush = 0.0

    def _load(self, name: str) -> dict:
        if name not in self._cache:
            try:
                with open(_path(name), "r", encoding="utf-8") as f:
                    self._cache[name] = json.load(f)
            except (FileNotFoundError, json.JSONDecodeError):
                self._cache[name] = {}
        return self._cache[name]

    def save(self, name: str, delay: bool = False) -> None:
        """Persist a store. delay=True batches writes for high-frequency changes."""
        self._dirty.add(name)
        if delay:
            if time.time() - self._last_flush < 2.0:
                return
        self.flush()

    def flush(self) -> None:
        self._last_flush = time.time()
        for name in list(self._dirty):
            self._dirty.discard(name)
            tmp = _path(name) + ".tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self._cache.get(name, {}), f, indent=2)
                os.replace(tmp, _path(name))
            except OSError as e:
                log.error("failed to save %s: %s", name, e)

    # ---- tickets ----
    def create_ticket(self, ticket: dict) -> dict:
        db = self._load("tickets")
        ticket_id = "T-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
        while ticket_id in db:
            ticket_id = "T-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
        ticket["id"] = ticket_id
        ticket.setdefault("status", "open")
        ticket.setdefault("created_at", int(time.time()))
        ticket.setdefault("claimed_by", None)
        ticket.setdefault("priority", "normal")
        ticket.setdefault("participants", [])
        ticket.setdefault("transcript_saved", False)
        db[ticket_id] = ticket
        self.save("tickets")
        return ticket

    def get_ticket_by_channel(self, channel_id: int) -> Optional[dict]:
        db = self._load("tickets")
        cid = str(channel_id)
        for t in db.values():
            if str(t.get("channel_id")) == cid:
                return t
        return None

    def update_ticket(self, ticket_id: str, **fields: Any) -> Optional[dict]:
        db = self._load("tickets")
        t = db.get(ticket_id)
        if not t:
            return None
        t.update(fields)
        self.save("tickets")
        return t

    def user_open_tickets(self, guild_id: int, user_id: int) -> list[dict]:
        db = self._load("tickets")
        return [
            t for t in db.values()
            if str(t.get("guild_id")) == str(guild_id)
            and str(t.get("user_id")) == str(user_id)
            and t.get("status") == "open"
        ]

    def guild_tickets(self, guild_id: int) -> list[dict]:
        db = self._load("tickets")
        return [t for t in db.values() if str(t.get("guild_id")) == str(guild_id)]

    # ---- feedback ----
    def add_feedback(self, ticket_id: str, user_id: int, rating: int, comment: str = "") -> None:
        db = self._load("feedback")
        db[ticket_id] = {
            "user_id": str(user_id),
            "rating": rating,
            "comment": comment,
            "created_at": int(time.time()),
        }
        self.save("feedback")

    def get_feedback(self, ticket_id: str) -> Optional[dict]:
        return self._load("feedback").get(ticket_id)

    def guild_feedback(self, guild_id: int) -> list[dict]:
        db = self._load("feedback")
        out = []
        for tid, fb in db.items():
            ticket = self._load("tickets").get(tid)
            if ticket and str(ticket.get("guild_id")) == str(guild_id):
                fb = dict(fb)
                fb["ticket_id"] = tid
                fb["ticket_type"] = ticket.get("type")
                out.append(fb)
        return out

    # ---- per-guild config ----
    def guild_config(self, guild_id: int) -> dict:
        db = self._load("config")
        return db.setdefault(str(guild_id), default_config())

    def set_guild_config(self, guild_id: int, cfg: dict) -> None:
        db = self._load("config")
        db[str(guild_id)] = cfg
        self.save("config")

    # ---- panel message tracking (buttons survive restarts) ----
    def panel_message(self, message_id: int) -> Optional[dict]:
        return self._load("panel_messages").get(str(message_id))

    def register_panel_message(self, message_id: int, guild_id: int) -> None:
        db = self._load("panel_messages")
        db[str(message_id)] = {"guild_id": str(guild_id), "message_id": str(message_id)}
        self.save("panel_messages")


def default_config() -> dict:
    return {
        "staff_role_id": None,
        "admin_role_id": None,
        "category_id": None,
        "transcript_channel_id": None,
        "log_channel_id": None,
        "max_open_tickets_per_user": 1,
        "auto_close_hours": 0,  # 0 = disabled
        "types": {
            "support": {
                "enabled": True,
                "name": "General Support",
                "staff_role_id": None,
                "category_id": None,
                "emoji": "\U0001f6e0",  # 🛠
            },
            "billing": {
                "enabled": True,
                "name": "Billing",
                "staff_role_id": None,
                "category_id": None,
                "emoji": "\U0001f4b3",  # 💳
            },
            "report": {
                "enabled": True,
                "name": "Report a User",
                "staff_role_id": None,
                "category_id": None,
                "emoji": "\U0001f6a8",  # 🚨
            },
        },
    }


store = Store()
