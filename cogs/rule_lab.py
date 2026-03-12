import discord
from discord.ext import commands
from core import settings, config
from utils import learning_engine

class RuleLab(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def update_rule_lab(self, channel: discord.TextChannel):
        print(f"[rule_lab] Updating rules from {channel.name}")
        messages = [m async for m in channel.history(limit=50)]
        messages.reverse()
        text = "\n".join([m.content for m in messages if m.content])
        guild_settings_ref = settings.ensure_guild_config(channel.guild.id)
        guild_settings_ref["rule_lab_text"] = text
        result = await learning_engine.sync_rule_lab_with_ai(guild_settings_ref)
        if result.get("updated"):
            print("[rule_lab] seuils ajustes via gpt-4o-mini")
        await settings.save_settings_async()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        
        guild_settings_ref = settings.ensure_guild_config(message.guild.id)
        lab_channel_id = guild_settings_ref.get("rule_lab_channel")
        
        # Check by ID or by name
        if (lab_channel_id and message.channel.id == lab_channel_id) or (not lab_channel_id and message.channel.name == "bot-rule-lab"):
            if message.content:
                await self.update_rule_lab(message.channel)
                try:
                    await message.add_reaction("✅")
                except:
                    pass

def setup(bot: commands.Bot):
    bot.add_cog(RuleLab(bot))
