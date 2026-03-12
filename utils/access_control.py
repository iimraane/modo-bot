import re

import discord


def extract_ids(raw_text: str) -> list[int]:
    found = re.findall(r"\d{5,}", raw_text or "")
    seen = set()
    out = []
    for item in found:
        value = int(item)
        if value not in seen:
            seen.add(value)
            out.append(value)
    return out


def parse_id_input(raw_text: str) -> list[int]:
    values = []
    seen = set()
    for chunk in re.split(r"[\s,;|]+", raw_text or ""):
        chunk = chunk.strip()
        if not chunk:
            continue
        digits = re.sub(r"\D", "", chunk)
        if not digits:
            continue
        value = int(digits)
        if value not in seen:
            seen.add(value)
            values.append(value)
    return values


def member_matches_ids(member: discord.Member, user_ids: list[int], role_ids: list[int]) -> bool:
    if member.id in set(user_ids or []):
        return True
    member_role_ids = {role.id for role in getattr(member, "roles", [])}
    return any(role_id in member_role_ids for role_id in set(role_ids or []))


def _is_staff(member: discord.Member) -> bool:
    perms = member.guild_permissions
    return (
        perms.administrator
        or perms.manage_guild
        or perms.manage_messages
        or perms.moderate_members
    )


def can_use_action(member: discord.Member, guild_conf: dict, action_name: str) -> bool:
    if member.guild_permissions.administrator:
        return True

    matrix = guild_conf.get("access_matrix", {})
    action_ref = matrix.get(action_name, {"user_ids": [], "role_ids": []})
    scoped = bool(action_ref.get("user_ids") or action_ref.get("role_ids"))
    if scoped:
        return member_matches_ids(member, action_ref.get("user_ids", []), action_ref.get("role_ids", []))

    if action_name == "admin_command":
        perms = member.guild_permissions
        return perms.manage_guild or perms.administrator
    if action_name == "report_error":
        return _is_staff(member)
    if action_name == "apply_sanction":
        return _is_staff(member)
    return False


def should_ignore_member(member: discord.Member, guild_conf: dict) -> bool:
    if member.id in set(guild_conf.get("excluded_user_ids", set())):
        return True
    excluded_role_ids = set(guild_conf.get("excluded_role_ids", set()))
    if excluded_role_ids and any(role.id in excluded_role_ids for role in getattr(member, "roles", [])):
        return True
    return False


def format_mentions(guild: discord.Guild, ids: list[int], kind: str) -> str:
    if not ids:
        return "Aucun"
    mentions = []
    for raw_id in ids[:15]:
        if kind == "user":
            member = guild.get_member(raw_id)
            mentions.append(member.mention if member else f"`{raw_id}`")
        else:
            role = guild.get_role(raw_id)
            mentions.append(role.mention if role else f"`{raw_id}`")
    if len(ids) > 15:
        mentions.append(f"... +{len(ids) - 15}")
    return ", ".join(mentions)
