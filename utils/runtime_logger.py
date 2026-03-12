import json
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

import aiohttp
import discord

from core import config


ROOT_LOG_DIR = Path("user_logs")
GLOBAL_LOG_PATH = ROOT_LOG_DIR / "runtime_errors.log"


def _timestamp() -> str:
    return datetime.now().isoformat(timespec="seconds")


def guild_log_dir(guild_id: int | str | None) -> Path:
    if guild_id is None:
        return ROOT_LOG_DIR / "global"
    return ROOT_LOG_DIR / "guilds" / str(guild_id)


def _append_lines(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def log_event(scope: str, message: str, guild_id: int | str | None = None, details: dict[str, Any] | None = None) -> None:
    stamp = _timestamp()
    detail_blob = ""
    if details:
        try:
            detail_blob = json.dumps(details, ensure_ascii=False, sort_keys=True)
        except Exception:
            detail_blob = str(details)

    lines = [f"[{stamp}] {scope}: {message}"]
    if detail_blob:
        lines.append(detail_blob)
    lines.append("")

    _append_lines(guild_log_dir(guild_id) / "events.log", lines)
    if guild_id is None:
        _append_lines(ROOT_LOG_DIR / "global_events.log", lines)


def log_exception(scope: str, exc: Exception, guild_id: int | str | None = None, details: dict[str, Any] | None = None) -> None:
    stamp = _timestamp()
    detail_blob = ""
    if details:
        try:
            detail_blob = json.dumps(details, ensure_ascii=False, sort_keys=True)
        except Exception:
            detail_blob = str(details)

    block = [
        f"[{stamp}] {scope}: {type(exc).__name__}: {exc}",
        detail_blob,
        traceback.format_exc(),
        "",
    ]
    _append_lines(GLOBAL_LOG_PATH, block)
    _append_lines(guild_log_dir(guild_id) / "errors.log", block)


async def notify_issue_webhook(scope: str, error: Exception | str, guild_id: int | str | None = None, details: dict[str, Any] | None = None) -> None:
    webhook_url = config.get_error_webhook_url()
    if not webhook_url:
        return

    description = str(error)
    embed = discord.Embed(
        title="Alerte runtime bot",
        color=discord.Color.orange(),
        description=f"```txt\n{scope}: {description[:1500]}\n```",
    )
    if guild_id is not None:
        embed.add_field(name="Guild", value=str(guild_id), inline=True)
    if details:
        try:
            payload = json.dumps(details, ensure_ascii=False, sort_keys=True)
        except Exception:
            payload = str(details)
        embed.add_field(name="Details", value=payload[:1000], inline=False)

    try:
        async with aiohttp.ClientSession() as session:
            webhook = discord.Webhook.from_url(webhook_url, session=session)
            await webhook.send(embed=embed)
    except Exception:
        pass
