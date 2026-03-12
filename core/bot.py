# core/bot.py
import discord
from discord.ext import commands
import aiohttp
import traceback
from core import config, settings
from utils import openai_client
from utils.runtime_logger import log_event, log_exception, notify_issue_webhook

class ModoBot(commands.Bot):
    def __init__(self):
        runtime_title = getattr(discord, "__title__", "unknown")
        if runtime_title != "discord.py":
            print(f"[boot] WARNING runtime discord charge: {runtime_title}. Ce projet suit la doc discord.py; un fork peut provoquer des bugs UI.")
            log_event("runtime_warning", f"Runtime charge: {runtime_title}")

        intents = discord.Intents.default()
        intents.message_content = True
        intents.guilds = True
        intents.members = True
        
        super().__init__(
            command_prefix="!",
            intents=intents,
            help_command=None
        )
        self.error_webhook_url = config.get_error_webhook_url()
        self._bootstrapped = False

    def bootstrap(self):
        if self._bootstrapped:
            return

        print("[bot] setup_hook appelé, chargement des cogs...")
        log_event("bootstrap", "Demarrage du bootstrap du bot")
        settings.load_settings()
        
        initial_extensions = [
            "cogs.moderation",
            "cogs.commands",
            "cogs.feedback_views",
            "cogs.admin_dashboard",
            "cogs.rule_lab"
        ]
        
        for extension in initial_extensions:
            try:
                self.load_extension(extension)
                print(f"[bot] Extension chargee : {extension}")
                log_event("extension_loaded", extension)
            except Exception as e:
                print(f"[bot] Erreur lors du chargement de {extension}: {e}")
                traceback.print_exc()
                log_exception("extension_load", e, details={"extension": extension})

        self._bootstrapped = True

    async def setup_hook(self):
        self.bootstrap()
        if hasattr(self, "tree"):
            try:
                synced = await self.tree.sync()
                print(f"[bot] {len(synced)} commandes slash synchronisees.")
            except Exception as e:
                print(f"[bot] Erreur sync slash commands: {e}")

    async def on_ready(self):
        print(f"[bot] Connecte en tant que {self.user} ({self.user.id})")
        log_event("bot_ready", f"Connecte en tant que {self.user} ({self.user.id})")
        # Ensure HTTP session is created for OpenAI client
        await openai_client._ensure_http_session()

    async def on_command_error(self, ctx: commands.Context, error: Exception):
        if isinstance(error, commands.CommandOnCooldown):
            return await ctx.reply(f"⏳ Doucement ! Réessaie dans {error.retry_after:.1f}s.", mention_author=False)
        if isinstance(error, commands.MissingPermissions):
            return await ctx.reply("⛔ Tu n'as pas les permissions pour cette commande.", mention_author=False)
        if isinstance(error, commands.BadArgument):
            return await ctx.reply("❌ Argument invalide.", mention_author=False)
        if isinstance(error, commands.CommandNotFound):
            return
            
        print(f"[cmd_error] {type(error).__name__}: {error}")
        log_exception("command_error", error, guild_id=getattr(getattr(ctx, "guild", None), "id", None), details={"command": getattr(getattr(ctx, "command", None), "name", None)})
        await self.send_error_webhook(error, ctx=ctx)

    async def on_error(self, event_method: str, *args, **kwargs):
        print(f"[bot_error] Erreur non gérée dans l'événement {event_method}")
        traceback.print_exc()
        
        import sys
        exc_type, exc_value, exc_traceback = sys.exc_info()
        if exc_value:
            log_exception("bot_event_error", exc_value)
            await notify_issue_webhook("bot_event_error", exc_value, details={"event_method": event_method})
            await self.send_error_webhook(exc_value, extra=f"Event: {event_method}")

    async def send_error_webhook(self, error: Exception, ctx: commands.Context = None, extra: str = None):
        if not self.error_webhook_url:
            return
            
        try:
            embed = discord.Embed(
                title="🚨 Erreur Critique du Bot",
                color=discord.Color.red(),
                description=f"```py\n{type(error).__name__}: {str(error)}\n```"
            )
            
            if ctx:
                embed.add_field(name="Auteur", value=ctx.author.mention)
                embed.add_field(name="Commande", value=ctx.message.content)
                embed.add_field(name="Salon", value=ctx.channel.mention if hasattr(ctx.channel, 'mention') else "MP")
                
            if extra:
                embed.add_field(name="Contexte info", value=extra)
                
            tb = "".join(traceback.format_exception(type(error), error, error.__traceback__))
            if len(tb) > 1000:
                tb = tb[-1000:]
                
            embed.add_field(name="Traceback", value=f"```py\n...{tb}\n```", inline=False)
            
            async with aiohttp.ClientSession() as session:
                webhook = discord.Webhook.from_url(self.error_webhook_url, session=session)
                await webhook.send(embed=embed)
                print("[bot] Traceback envoye au Webhook d'erreurs.")
        except Exception as e:
            print(f"[bot] Echec de l'envoi de l'alerte webhook : {e}")

    async def close(self):
        print("[shutdown] fermeture propre…")
        log_event("shutdown", "Fermeture propre du bot")
        try:
            await settings.save_settings_async()
        except Exception as e:
            print(f"[shutdown] save_settings_async error: {e}")
            log_exception("shutdown_save", e)
            
        await openai_client.close_session()
        await super().close()
