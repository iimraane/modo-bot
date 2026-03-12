import asyncio
import json
import re
import time
from pathlib import Path

import discord

from core import config, settings
from utils import openai_client


def feedback_file_path(guild_id: int | str) -> Path:
    return Path(config.FEEDBACK_MEMORY_DIR) / f"{guild_id}.json"


def _read_feedback_entries(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    return data if isinstance(data, list) else []


def _write_feedback_entries(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(entries, handle, indent=2, ensure_ascii=False)
    tmp.replace(path)


async def load_feedback_entries(guild_id: int | str) -> list[dict]:
    return await asyncio.to_thread(_read_feedback_entries, feedback_file_path(guild_id))


def parse_footer_metadata(footer_text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for key in ("guild", "channel", "message", "author"):
        match = re.search(rf"{key}=(\d+)", footer_text)
        if match:
            out[key] = int(match.group(1))
    return out


async def _fetch_source_message(bot: discord.Client, guild: discord.Guild, source_metadata: dict[str, int]) -> discord.Message | None:
    channel_id = source_metadata.get("channel")
    message_id = source_metadata.get("message")
    if not channel_id or not message_id:
        return None
    channel = bot.get_channel(channel_id) or guild.get_channel(channel_id)
    if channel is None or not hasattr(channel, "fetch_message"):
        return None
    try:
        return await channel.fetch_message(message_id)
    except Exception:
        return None


async def fetch_previous_messages_from_author(message: discord.Message, limit: int = 2) -> list[dict]:
    collected = []
    async for previous in message.channel.history(limit=30, before=message):
        if previous.author.id != message.author.id:
            continue
        content = (previous.content or "").strip()
        if not content and not previous.attachments:
            continue
        collected.append(
            {
                "message_id": previous.id,
                "created_at": previous.created_at.isoformat(),
                "content": content[:500],
            }
        )
        if len(collected) >= limit:
            break
    collected.reverse()
    return collected


def _infer_keywords(message_text: str, fallback_pattern: str, raw_keywords: str) -> list[str]:
    if raw_keywords.strip():
        tokens = re.split(r"[\n,;|]+", raw_keywords)
        return [token.strip()[:60] for token in tokens if token.strip()]
    source = message_text or fallback_pattern
    words = re.findall(r"[A-Za-zÀ-ÿ0-9']{3,}", source)
    seen = set()
    out = []
    for word in words:
        key = word.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(word[:60])
        if len(out) >= 8:
            break
    return out


async def sync_rule_lab_with_ai(guild_conf: dict) -> dict:
    rule_text = (guild_conf.get("rule_lab_text") or "").strip()
    if not rule_text:
        return {"updated": False, "reason": "Aucun texte Rule Lab."}
    if not guild_conf.get("ai_rule_engine_enabled", True):
        return {"updated": False, "reason": "Moteur IA Rule Lab desactive."}

    system_prompt = (
        "Tu aides a parametrer un bot de moderation Discord. "
        "Analyse les regles serveur et retourne un JSON avec summary, keywords, "
        "note et category_thresholds. Les seuils doivent etre entre 0.0 et 1.0."
    )
    user_prompt = json.dumps(
        {
            "rules_text": rule_text,
            "current_thresholds": guild_conf.get("category_thresholds", config.default_category_thresholds()),
            "allowed_categories": [key for key, _ in config.CATEGORY_CHOICES],
        },
        ensure_ascii=False,
    )
    data = await openai_client.call_json_chat(config.RULES_MODEL, system_prompt, user_prompt)
    if not data:
        return {"updated": False, "reason": "Aucune reponse IA."}

    thresholds = data.get("category_thresholds") or {}
    cleaned = {}
    for key, _label in config.CATEGORY_CHOICES:
        raw = thresholds.get(key, guild_conf.get("category_thresholds", {}).get(key, 0.5))
        try:
            cleaned[key] = max(0.0, min(1.0, float(raw)))
        except Exception:
            cleaned[key] = guild_conf.get("category_thresholds", {}).get(key, 0.5)

    guild_conf["category_thresholds"] = cleaned
    guild_conf["rule_lab_summary"] = str(data.get("summary", ""))[:2000]
    guild_conf["rule_lab_keywords"] = [str(item)[:80] for item in (data.get("keywords") or [])[:20]]
    guild_conf["ai_last_threshold_note"] = str(data.get("note", ""))
    return {"updated": True, "reason": guild_conf["ai_last_threshold_note"]}


async def _autotune_from_feedback(guild_id: int | str, guild_conf: dict, entries: list[dict], force: bool = False) -> dict:
    if not guild_conf.get("ai_feedback_autotune_enabled", True):
        return {"updated": False, "reason": "Autotune feedback desactive."}

    batch_size = max(1, int(guild_conf.get("ai_feedback_batch_size", 5)))
    processed = int(guild_conf.get("ai_feedback_processed_count", 0))
    if not force and len(entries) - processed < batch_size:
        return {"updated": False, "reason": "Batch non atteint."}

    system_prompt = (
        "Tu ajustes les seuils d'un bot de moderation Discord a partir d'un historique "
        "d'erreurs signalees par le staff. Retourne un JSON avec category_thresholds et note. "
        "Les seuils doivent rester entre 0.0 et 1.0."
    )
    user_prompt = json.dumps(
        {
            "feedback_errors": entries,
            "current_thresholds": guild_conf.get("category_thresholds", config.default_category_thresholds()),
            "allowed_categories": [key for key, _ in config.CATEGORY_CHOICES],
        },
        ensure_ascii=False,
    )
    data = await openai_client.call_json_chat(config.RULES_MODEL, system_prompt, user_prompt)
    if not data:
        return {"updated": False, "reason": "Aucune reponse IA."}

    updated = {}
    for key, _label in config.CATEGORY_CHOICES:
        raw = (data.get("category_thresholds") or {}).get(key, guild_conf.get("category_thresholds", {}).get(key, 0.5))
        try:
            updated[key] = max(0.0, min(1.0, float(raw)))
        except Exception:
            updated[key] = guild_conf.get("category_thresholds", {}).get(key, 0.5)

    guild_conf["category_thresholds"] = updated
    guild_conf["ai_feedback_processed_count"] = len(entries)
    guild_conf["ai_last_threshold_note"] = str(data.get("note", ""))
    await settings.save_settings_async()
    return {"updated": True, "reason": guild_conf["ai_last_threshold_note"]}


async def record_feedback_error(
    bot: discord.Client,
    interaction: discord.Interaction,
    source_metadata: dict[str, int],
    corrected_category: str,
    corrected_threshold: float,
    keyword_pattern: str,
    keyword_notes: str,
    original_categories: list[str],
    original_score: float,
) -> dict:
    if interaction.guild is None:
        return {"saved": False, "reason": "Aucune alerte source."}

    source_message = await _fetch_source_message(bot, interaction.guild, source_metadata)
    if source_message is None:
        return {"saved": False, "reason": "Message source introuvable."}

    previous_messages = await fetch_previous_messages_from_author(source_message, limit=2)
    entry = {
        "timestamp": int(time.time()),
        "reported_by_id": interaction.user.id,
        "reported_by_name": str(interaction.user),
        "target_user_id": source_message.author.id,
        "target_user_name": str(source_message.author),
        "channel_id": source_message.channel.id,
        "message_id": source_message.id,
        "message_url": source_message.jump_url,
        "message_content": (source_message.content or "")[:2000],
        "attachments": [att.url for att in source_message.attachments],
        "original_categories": original_categories,
        "original_score": original_score,
        "corrected_category": corrected_category,
        "corrected_threshold": corrected_threshold,
        "keyword_pattern": keyword_pattern,
        "keywords": _infer_keywords(source_message.content or "", keyword_pattern, keyword_notes),
        "previous_messages": previous_messages,
    }

    path = feedback_file_path(interaction.guild.id)
    entries = await load_feedback_entries(interaction.guild.id)
    entries.append(entry)
    await asyncio.to_thread(_write_feedback_entries, path, entries)

    guild_conf = settings.ensure_guild_config(interaction.guild.id)
    autotune = await _autotune_from_feedback(interaction.guild.id, guild_conf, entries)
    return {
        "saved": True,
        "count": len(entries),
        "autotune_updated": autotune.get("updated", False),
        "autotune_reason": autotune.get("reason", ""),
    }


async def force_autotune_feedback(guild_id: int | str, guild_conf: dict) -> dict:
    entries = await load_feedback_entries(guild_id)
    if not entries:
        return {"updated": False, "reason": "Aucune erreur feedback enregistree."}
    result = await _autotune_from_feedback(guild_id, guild_conf, entries, force=True)
    if result.get("updated"):
        await settings.save_settings_async()
    return result
