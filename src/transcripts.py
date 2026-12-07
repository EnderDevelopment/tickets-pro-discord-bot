import os
import json
from datetime import datetime, timezone

from .storage import store


class TranscriptError(Exception):
    pass


async def save_transcript(channel, ticket: dict, closer_id: int) -> str:
    """Fetch channel history and save an HTML transcript.

    Returns the path to the transcript file. Also posts an embed summary
    to the configured transcript channel, if set.
    """
    guild = channel.guild
    cfg = store.guild_config(guild.id)

    lines = []
    last_author = None
    try:
        async for msg in channel.history(limit=None, oldest_first=True):
            ts = msg.created_at.strftime("%Y-%m-%d %H:%M:%S UTC")
            content = msg.content or ""
            attachments = " ".join(a.url for a in msg.attachments)
            if attachments:
                content += f" [attachments: {attachments}]"
            embeds_desc = " ".join(
                (e.title or "") + " " + (e.description or "") for e in msg.embeds
            ).strip()
            if embeds_desc:
                content += f" [embed: {embeds_desc}]"
            lines.append(
                f'<div class="msg{" system" if msg.author.bot else ""}">'
                f'<span class="time">{ts}</span> '
                f'<b>{_esc(str(msg.author))}</b>: {_esc(content)}</div>'
            )
            last_author = str(msg.author)
    except Exception as e:
        raise TranscriptError(f"could not read channel history: {e}") from e

    created = datetime.fromtimestamp(ticket.get("created_at", 0), tz=timezone.utc)
    closed = datetime.now(timezone.utc)
    html = _TEMPLATE.format(
        ticket_id=_esc(ticket["id"]),
        ticket_type=_esc(str(ticket.get("type"))),
        user=_esc(str(ticket.get("user_tag"))),
        guild=_esc(guild.name),
        channel=_esc(channel.name),
        created=created.strftime("%Y-%m-%d %H:%M:%S UTC"),
        closed=closed.strftime("%Y-%m-%d %H:%M:%S UTC"),
        closer=_esc(str(closer_id)),
        body="\n".join(lines) or '<div class="msg">No messages.</div>',
        first_msg=lines[0].split("</b>: ", 1)[-1].replace("</div>", "") if lines else "",
        last_author=_esc(last_author or "n/a"),
        message_count=len(lines),
    )

    fname = f"{guild.id}-{ticket['id']}-{channel.name}.html"
    dir_path = os.path.join(os.path.dirname(__file__), "..", "data", "transcripts")
    os.makedirs(dir_path, exist_ok=True)
    path = os.path.join(dir_path, fname)
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)

    # Post summary to transcript channel
    tch_id = cfg.get("transcript_channel_id")
    if tch_id:
        tch = channel.guild.get_channel(int(tch_id))
        if tch:
            embed = {
                "title": f"Transcript — Ticket {ticket['id']} ({ticket.get('type')})",
                "description": (
                    f"User: {ticket.get('user_tag')}\n"
                    f"Opened: {created.strftime('%Y-%m-%d %H:%M UTC')}\n"
                    f"Closed by: <@{closer_id}>\n"
                    f"Messages: {len(lines)}"
                ),
            }
            try:
                await tch.send(embed=embed, file=__import__("discord").File(path))
            except Exception:
                pass  # transcript file is still saved locally

    return path


def _esc(s: str) -> str:
    return (
        s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )


_TEMPLATE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Ticket {ticket_id}</title>
<style>
body{{font-family:sans-serif;background:#2b2d31;color:#dbdee1;max-width:900px;margin:2em auto;padding:0 1em}}
h1{{color:#fff;font-size:1.4em}} .meta{{color:#949ba4;font-size:.9em;margin-bottom:1.5em}}
.msg{{padding:6px 10px;border-radius:6px;margin:4px 0;background:#313338}}
.msg.system{{opacity:.7;font-style:italic}}
.time{{color:#949ba4;font-size:.8em;margin-right:8px}}
</style></head><body>
<h1>Ticket {ticket_id} — {ticket_type}</h1>
<div class="meta">
Guild: {guild} &middot; Channel: {channel}<br>
Opened by: {user} at {created}<br>
Closed by: {closer} at {closed} &middot; {message_count} messages<br>
Last author: {last_author}
</div>
{body}
</body></html>
"""
