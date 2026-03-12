import re

import discord
from discord.ext import commands
from discord.ext.commands import BucketType, has_permissions

from cogs.feedback_views import CategoryPickerView
from core import config, settings


def parse_message_link(link: str):
    match = re.search(r"/channels/(\d+)/(\d+)/(\d+)$", (link or "").strip())
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


class Commands(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="help")
    @commands.cooldown(1, config.COMMAND_COOLDOWN_SEC, BucketType.user)
    async def help_command(self, ctx: commands.Context):
        if ctx.guild is None:
            await ctx.send("❌ Commande reservee a un serveur.")
            return

        conf = settings.ensure_guild_config(ctx.guild.id)
        alert_mention = "Non defini"
        if conf.get("alert_channel"):
            channel = self.bot.get_channel(conf["alert_channel"])
            alert_mention = channel.mention if channel else f"`{conf['alert_channel']}`"

        embed = discord.Embed(
            title="Aide Omni Bot",
            description="Le dashboard admin pilote presque tout le bot. Les commandes texte restantes sont volontairement limitees.",
            color=discord.Color.blurple(),
        )
        embed.add_field(name="`!admin` / `!dashboard`", value="Ouvre le dashboard admin complet.", inline=False)
        embed.add_field(name="`!set #channel`", value="Definit rapidement le salon d'alertes.", inline=False)
        embed.add_field(name="`!flag <lien_message>`", value="Ouvre un panneau de correction manuelle pour un message precis.", inline=False)
        embed.add_field(name="Etat actuel", value=f"Salon d'alertes : {alert_mention}", inline=False)
        await ctx.send(embed=embed)

    @commands.command(name="set")
    @has_permissions(manage_guild=True)
    @commands.cooldown(1, config.COMMAND_COOLDOWN_SEC, BucketType.user)
    async def set_alert_channel(self, ctx: commands.Context, channel: discord.TextChannel):
        if ctx.guild is None:
            await ctx.send("❌ Commande reservee a un serveur.")
            return
        conf = settings.ensure_guild_config(ctx.guild.id)
        conf["alert_channel"] = channel.id
        await settings.save_settings_async()
        await ctx.send(f"✅ Salon d'alertes defini sur {channel.mention}")

    @commands.command(name="flag")
    @has_permissions(manage_guild=True)
    @commands.cooldown(1, config.COMMAND_COOLDOWN_SEC, BucketType.user)
    async def flag(self, ctx: commands.Context, message_link: str):
        if ctx.guild is None:
            await ctx.send("❌ Commande reservee a un serveur.")
            return

        ids = parse_message_link(message_link)
        if not ids:
            await ctx.send("❌ Lien invalide. Exemple: https://discord.com/channels/<guild>/<channel>/<message>")
            return

        guild_id, channel_id, message_id = ids
        if guild_id != ctx.guild.id:
            await ctx.send("❌ Ce message n'appartient pas a ce serveur.")
            return

        channel = self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
        try:
            message = await channel.fetch_message(message_id)
        except Exception:
            await ctx.send("❌ Message introuvable.")
            return

        content_preview = (message.content or "[Aucun texte]").strip()
        if len(content_preview) > 600:
            content_preview = content_preview[:600] + "..."

        embed = discord.Embed(
            title="Correction manuelle",
            description=f"Message de {message.author.mention} dans {channel.mention}",
            color=discord.Color.blurple(),
        )
        embed.add_field(name="Contenu", value=content_preview or "[Aucun texte]", inline=False)
        embed.add_field(name="Lien", value=message.jump_url, inline=False)

        default_category = "harassment"
        default_score = 0.20
        default_pattern = re.escape(message.content or "").replace(r"\ ", " ") if message.content else ".*"
        default_keywords = ", ".join(re.findall(r"[A-Za-zÀ-ÿ0-9']{3,}", message.content or "")[:8])
        footer_text = f"guild={ctx.guild.id} | channel={channel.id} | message={message.id} | author={message.author.id}"
        view = CategoryPickerView(
            self.bot,
            ctx.guild.id,
            default_category,
            default_score,
            default_pattern,
            default_keywords,
            [],
            default_score,
            footer_text,
        )
        await ctx.send(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())


def setup(bot: commands.Bot):
    bot.add_cog(Commands(bot))
