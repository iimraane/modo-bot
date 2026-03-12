# cogs/moderation.py
import discord
from discord.ext import commands
from typing import List
from core import settings, config
from utils import access_control, context_manager, openai_client, heuristics
from utils.runtime_logger import log_event
import time
import os
import json

def log_user_incident(guild_id: int, user: discord.Member, message: discord.Message, trigger_cats: list, max_score: float, action: str = "Alert_sent"):
    g_id = str(guild_id)
    u_id = str(user.id)
    path = f"user_logs/{g_id}_{u_id}.json"
    
    entry = {
        "timestamp": time.time(),
        "action": action,
        "message_id": message.id,
        "content": message.content,
        "categories": trigger_cats,
        "max_score": max_score,
        "attachments": [att.url for att in message.attachments]
    }
    
    logs = []
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                logs = json.load(f)
        except:
            pass
            
    logs.append(entry)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(logs, f, indent=2, ensure_ascii=False)

# Currently we still use views defined later, we will load them dynamically if needed.
# But for now we must handle send_alert safely.

class Moderation(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    def _looks_like_command(self, message: discord.Message) -> bool:
        prefix = self.bot.command_prefix
        content = (message.content or "").strip()
        if isinstance(prefix, str):
            return bool(content) and content.startswith(prefix)
        if isinstance(prefix, (list, tuple)):
            return any(content.startswith(item) for item in prefix if isinstance(item, str))
        return False

    async def _recent_author_context(self, message: discord.Message, limit: int = 2) -> list[str]:
        lines = []
        async for previous in message.channel.history(limit=25, before=message):
            if previous.author.id != message.author.id:
                continue
            content = (previous.content or "").strip()
            if not content:
                continue
            lines.append(content[:180])
            if len(lines) >= limit:
                break
        lines.reverse()
        return lines

    async def send_alert(self, guild_id: int, message: discord.Message, categories: List[str], max_score: float):
        guild_settings = settings.ensure_guild_config(guild_id)
        alert_channel_id = guild_settings.get("alert_channel")
        
        if not alert_channel_id:
            print("[alert] aucun salon d’alertes défini")
            return
            
        channel = self.bot.get_channel(alert_channel_id)
        if not channel:
            print("[alert] channel introuvable")
            return

        print(f"[alert] envoi alerte → guild={guild_id} ch={channel.id} cats={categories} max={max_score:.2f}")
        log_event(
            "alert_sent",
            "Alerte envoyee",
            guild_id=guild_id,
            details={"channel_id": channel.id, "categories": categories, "max_score": round(max_score, 4), "message_id": message.id},
        )
        embed = discord.Embed(
            title="⚠️ Contenu suspect détecté",
            description=f"Message de {message.author.mention} dans {message.channel.mention}",
            color=discord.Color.red(),
        )
        
        safe_content = message.content if message.content else "[Aucun texte]"
        if len(safe_content) > 1000:
            safe_content = safe_content[:1000] + "…"
        embed.add_field(name="Contenu", value=safe_content, inline=False)

        if categories:
            embed.add_field(name="Categories", value=", ".join(sorted(set(categories))), inline=False)
            
        embed.add_field(name="Score max", value=f"{max_score:.2f}", inline=True)
        embed.add_field(name="Seuil (gravity)", value=f"{guild_settings.get('gravity', 0.5):.2f}", inline=True)
        embed.add_field(name="Lien", value=message.jump_url, inline=False)

        recent_lines = await self._recent_author_context(message)
        if recent_lines:
            embed.add_field(
                name="Contexte auteur recent",
                value="\n".join(f"- {line}" for line in recent_lines),
                inline=False,
            )

        image_urls = [
            att.url for att in message.attachments 
            if any(att.filename.lower().endswith(ext) for ext in [".png", ".jpg", ".jpeg", ".gif", ".webp"])
        ]
        if image_urls:
            embed.add_field(name="Images", value="\n".join(image_urls[:5]), inline=False)
        embed.set_footer(text=f"guild={guild_id} | channel={message.channel.id} | message={message.id} | author={message.author.id}")

        from cogs.feedback_views import build_alert_view
        view = build_alert_view(self.bot, guild_id, message.jump_url, guild_settings)
        await channel.send(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
        
        log_user_incident(guild_id, message.author, message, categories, max_score, action="Alert Generated")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        if self._looks_like_command(message):
            return

        guild_settings_ref = settings.ensure_guild_config(message.guild.id)

        if not guild_settings_ref.get("moderation_enabled", True):
            return

        if message.channel.id in guild_settings_ref.get("excluded", set()):
            print(f"[flow] ch exclu -> {message.channel.id}")
            return

        if access_control.should_ignore_member(message.author, guild_settings_ref):
            print(f"[flow] auteur exclu -> {message.author.id}")
            return

        # 1) Current message score via OpenAI
        current_inputs = context_manager.build_inputs_current(message)
        
        # Inject Rule Lab context if available
        rule_lab_text = guild_settings_ref.get("rule_lab_text", "")
        if rule_lab_text and isinstance(current_inputs, list):
            current_inputs.insert(0, {"type": "text", "text": f"IMPORTANT SERVER RULES CONTEXT:\n{rule_lab_text}\n\nEVALUATE THE FOLLOWING MESSAGE BASED ON THESE RULES:\n"})
            
        result1 = await openai_client.call_omni_moderation(current_inputs)
        scores = openai_client.extract_scores_from_first_result(result1)

        # 2) Overrides via local feedback rules and abbreviations
        current_text = (message.content or "").strip() or "[no text]"
        scores = heuristics.apply_feedback_overrides(scores, current_text, guild_settings_ref)
        scores = heuristics.apply_abbrev_overrides(scores, current_text, str(message.guild.id))

        # 3) Decision making
        mentions_ids = [m.id for m in message.mentions]
        trigger, cats, max_score = heuristics.decide_trigger(scores, current_text, mentions_ids, guild_settings_ref)

        # 4) Optional: secondary pass with context (to improve context-awareness but not trigger forcefully)
        BORDER_LOW, BORDER_HIGH = 0.40, 0.60
        if (not trigger) and any(BORDER_LOW <= v <= BORDER_HIGH for v in scores.values()):
            context_text = context_manager.build_context_text_only(message)
            _ = await openai_client.call_omni_moderation([{"type": "text", "text": context_text}])

        # 5) Act upon decision
        if trigger:
            await self.send_alert(message.guild.id, message, cats, max_score)

        # 6) Keep message in context
        context_manager.add_message_to_context(message)

def setup(bot: commands.Bot):
    bot.add_cog(Moderation(bot))
