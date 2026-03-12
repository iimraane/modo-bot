import re
import traceback
from datetime import timedelta

import discord
from discord.ext import commands

from cogs.moderation import log_user_incident
from core import config, settings
from utils import access_control, heuristics, learning_engine
from utils.runtime_logger import log_event, log_exception, notify_issue_webhook


def _extract_alert_values(embed: discord.Embed) -> tuple[list[str], float, str]:
    categories = []
    score_max = 0.20
    content_val = ""
    for field in embed.fields:
        lowered = field.name.lower()
        if lowered == "categories":
            categories = [item.strip() for item in (field.value or "").split(",") if item.strip()]
        elif lowered == "score max":
            try:
                score_max = float(field.value)
            except Exception:
                pass
        elif lowered == "contenu":
            content_val = field.value or ""
    if content_val.endswith("..."):
        content_val = content_val[:-3]
    elif content_val.endswith("…"):
        content_val = content_val[:-1]
    return categories, score_max, content_val


def _extract_footer_text(embed: discord.Embed | None) -> str:
    if embed is None or not embed.footer:
        return ""
    return embed.footer.text or ""


def _has_discord_sanction_permission(member: discord.Member, sanction_kind: str) -> bool:
    perms = member.guild_permissions
    if sanction_kind == "timeout":
        return perms.moderate_members or perms.administrator
    if sanction_kind == "kick":
        return perms.kick_members or perms.administrator
    if sanction_kind == "ban":
        return perms.ban_members or perms.administrator
    return perms.administrator


class FeedbackScoreModal(discord.ui.Modal):
    def __init__(
        self,
        bot: commands.Bot,
        guild_id: int,
        category: str,
        default_score: float,
        default_pattern: str,
        default_keywords: str,
        original_categories: list[str],
        original_score: float,
        source_footer_text: str,
    ):
        self.bot = bot
        self.guild_id = guild_id
        self.category_value = category
        self.original_categories = original_categories
        self.original_score = original_score
        self.source_metadata = learning_engine.parse_footer_metadata(source_footer_text)
        self.score = discord.ui.InputText(
            label="Seuil correct (0.0 a 1.0)",
            value=f"{max(0.0, min(1.0, default_score)):.2f}",
            max_length=6,
            required=True,
        )
        self.pattern = discord.ui.InputText(
            label="Motif / regex de rappel",
            style=discord.InputTextStyle.paragraph,
            value=default_pattern[:1800],
            max_length=1900,
            required=False,
            placeholder="Vide = reprise du message source",
        )
        self.keywords = discord.ui.InputText(
            label="Mots-cles associes",
            style=discord.InputTextStyle.paragraph,
            value=default_keywords[:900],
            max_length=1000,
            required=False,
            placeholder="Separes par virgules ou retours ligne",
        )
        super().__init__(
            self.score,
            self.pattern,
            self.keywords,
            title="Corriger cette alerte",
            timeout=300,
        )

    async def _handle_submit(self, interaction: discord.Interaction):
        try:
            if interaction.guild is None or not isinstance(interaction.user, discord.Member):
                await interaction.response.send_message("❌ Interaction invalide.", ephemeral=True)
                return

            guild_conf = settings.ensure_guild_config(self.guild_id)
            if not access_control.can_use_action(interaction.user, guild_conf, "report_error"):
                await interaction.response.send_message("⛔ Tu peux voir l'alerte mais pas signaler une erreur.", ephemeral=True)
                return

            try:
                value = float((self.score.value or "").strip())
            except Exception:
                await interaction.response.send_message("❌ Seuil invalide.", ephemeral=True)
                return
            if not (0.0 <= value <= 1.0):
                await interaction.response.send_message("❌ Le seuil doit etre entre 0.0 et 1.0.", ephemeral=True)
                return

            pattern = (self.pattern.value or "").strip()
            if not pattern:
                embed = interaction.message.embeds[0] if interaction.message and interaction.message.embeds else None
                if embed:
                    _cats, _score, content_val = _extract_alert_values(embed)
                    pattern = re.escape(content_val).replace(r"\ ", " ") if content_val else ".*"
                else:
                    pattern = ".*"

            try:
                re.compile(pattern, flags=re.UNICODE)
            except re.error as exc:
                await interaction.response.send_message(f"❌ Regex invalide: {exc}", ephemeral=True)
                return

            await interaction.response.defer(ephemeral=True)
            heuristics.upsert_feedback_rule(guild_conf, pattern, self.category_value, float(value), interaction.user.id)
            result = await learning_engine.record_feedback_error(
                bot=self.bot,
                interaction=interaction,
                source_metadata=self.source_metadata,
                corrected_category=self.category_value,
                corrected_threshold=float(value),
                keyword_pattern=pattern,
                keyword_notes=self.keywords.value or "",
                original_categories=self.original_categories,
                original_score=self.original_score,
            )
            await settings.save_settings_async()

            note = f"✅ Correction enregistree : `{self.category_value}` -> `{value:.2f}`."
            if result.get("saved"):
                note += f"\nFichier d'erreurs: `{result.get('count', 0)}` entrees."
            if result.get("autotune_updated"):
                note += "\nIA: seuils reajustes via gpt-4o-mini."
            elif result.get("autotune_reason"):
                note += f"\nIA: {result['autotune_reason']}"
            log_event(
                "feedback_saved",
                "Correction feedback enregistree",
                guild_id=self.guild_id,
                details={"category": self.category_value, "threshold": value, "user_id": interaction.user.id},
            )
            await interaction.followup.send(note, ephemeral=True)
        except Exception as exc:
            print(f"[feedback_modal] {type(exc).__name__}: {exc}")
            traceback.print_exc()
            log_exception("feedback_modal", exc, guild_id=self.guild_id, details={"user_id": getattr(interaction.user, "id", None)})
            await notify_issue_webhook("feedback_modal", exc, guild_id=self.guild_id, details={"user_id": getattr(interaction.user, "id", None)})
            if interaction.response.is_done():
                await interaction.followup.send("❌ Erreur pendant l'enregistrement du feedback. Regarde la console du bot.", ephemeral=True)
            else:
                await interaction.response.send_message("❌ Erreur pendant l'enregistrement du feedback. Regarde la console du bot.", ephemeral=True)

    async def callback(self, interaction: discord.Interaction):
        await self._handle_submit(interaction)

    async def on_submit(self, interaction: discord.Interaction):
        await self._handle_submit(interaction)


class CategorySelect(discord.ui.Select):
    def __init__(
        self,
        bot: commands.Bot,
        guild_id: int,
        default_category: str,
        default_score: float,
        default_pattern: str,
        default_keywords: str,
        original_categories: list[str],
        original_score: float,
        source_footer_text: str,
    ):
        label_map = dict(config.CATEGORY_CHOICES)
        options = [discord.SelectOption(label=label, value=val) for val, label in config.CATEGORY_CHOICES]
        super().__init__(
            placeholder=f"Choisir une categorie (actuelle: {label_map.get(default_category, default_category)})",
            min_values=1,
            max_values=1,
            options=options,
        )
        self.bot = bot
        self.guild_id = guild_id
        self.default_score = default_score
        self.default_pattern = default_pattern
        self.default_keywords = default_keywords
        self.original_categories = original_categories
        self.original_score = original_score
        self.source_footer_text = source_footer_text

    async def callback(self, interaction: discord.Interaction):
        chosen = self.values[0]
        await interaction.response.send_modal(
            FeedbackScoreModal(
                bot=self.bot,
                guild_id=self.guild_id,
                category=chosen,
                default_score=self.default_score,
                default_pattern=self.default_pattern,
                default_keywords=self.default_keywords,
                original_categories=self.original_categories,
                original_score=self.original_score,
                source_footer_text=self.source_footer_text,
            )
        )


class CategoryPickerView(discord.ui.View):
    def __init__(
        self,
        bot: commands.Bot,
        guild_id: int,
        default_category: str,
        default_score: float,
        default_pattern: str,
        default_keywords: str,
        original_categories: list[str],
        original_score: float,
        source_footer_text: str,
    ):
        super().__init__(timeout=600)
        self.bot = bot
        self.guild_id = guild_id
        self.default_category = default_category
        self.default_score = default_score
        self.default_pattern = default_pattern
        self.default_keywords = default_keywords
        self.original_categories = original_categories
        self.original_score = original_score
        self.source_footer_text = source_footer_text
        self.add_item(
            CategorySelect(
                bot,
                guild_id,
                default_category,
                default_score,
                default_pattern,
                default_keywords,
                original_categories,
                original_score,
                source_footer_text,
            )
        )

        quick = discord.ui.Button(
            label=f"Corriger en {dict(config.CATEGORY_CHOICES).get(default_category, default_category)}",
            style=discord.ButtonStyle.primary,
        )

        async def quick_callback(interaction: discord.Interaction):
            await interaction.response.send_modal(
                FeedbackScoreModal(
                    bot=self.bot,
                    guild_id=self.guild_id,
                    category=self.default_category,
                    default_score=self.default_score,
                    default_pattern=self.default_pattern,
                    default_keywords=self.default_keywords,
                    original_categories=self.original_categories,
                    original_score=self.original_score,
                    source_footer_text=self.source_footer_text,
                )
            )

        quick.callback = quick_callback
        self.add_item(quick)


class AlertActionsView(discord.ui.View):
    def __init__(self, bot: commands.Bot, guild_id: int, message_url: str, sanction_actions: list[dict]):
        super().__init__(timeout=None)
        self.bot = bot
        self.guild_id = guild_id
        self.message_url = message_url
        self.sanction_actions = sanction_actions
        self._build()

    def _build(self) -> None:
        self.clear_items()
        self.add_item(
            discord.ui.Button(
                label="Ouvrir le message",
                style=discord.ButtonStyle.link,
                url=self.message_url,
                row=0,
            )
        )

        report = discord.ui.Button(
            label="Signaler une erreur",
            style=discord.ButtonStyle.secondary,
            custom_id=f"report_error_{self.guild_id}",
            row=1,
        )
        report.callback = self._report_callback
        self.add_item(report)

        for index, action in enumerate(self.sanction_actions[:3]):
            button = discord.ui.Button(
                label=action.get("label", action.get("id", "Action")),
                style=discord.ButtonStyle.danger,
                custom_id=f"{action.get('id', 'action')}_{self.guild_id}_{index}",
                row=1,
            )

            async def sanction_callback(interaction: discord.Interaction, action_ref=action):
                await self._handle_sanction(interaction, action_ref)

            button.callback = sanction_callback
            self.add_item(button)

    async def _report_callback(self, interaction: discord.Interaction):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("❌ Interaction invalide.", ephemeral=True)
            return

        guild_conf = settings.ensure_guild_config(self.guild_id)
        if not access_control.can_use_action(interaction.user, guild_conf, "report_error"):
            await interaction.response.send_message("⛔ Tu n'as pas acces au signalement d'erreur.", ephemeral=True)
            return

        embed = interaction.message.embeds[0] if interaction.message and interaction.message.embeds else None
        default_category = "harassment"
        default_score = 0.20
        default_pattern = ""
        default_keywords = ""
        original_categories: list[str] = []
        original_score = default_score
        source_footer_text = _extract_footer_text(embed)

        if embed:
            original_categories, original_score, content_val = _extract_alert_values(embed)
            if original_categories:
                default_category = original_categories[0]
            default_score = original_score
            if content_val.strip():
                default_pattern = re.escape(content_val).replace(r"\ ", " ")
                words = re.findall(r"[A-Za-zÀ-ÿ0-9']{3,}", content_val)
                default_keywords = ", ".join(words[:8])

        view = CategoryPickerView(
            self.bot,
            self.guild_id,
            default_category,
            default_score,
            default_pattern,
            default_keywords,
            original_categories,
            original_score,
            source_footer_text,
        )
        await interaction.response.send_message(
            "Choisis une categorie ou corrige directement la categorie actuelle.",
            view=view,
            ephemeral=True,
        )
        log_event("feedback_report_open", "Ouverture du panneau de correction", guild_id=self.guild_id, details={"user_id": interaction.user.id})

    async def _handle_sanction(self, interaction: discord.Interaction, action: dict):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("❌ Interaction invalide.", ephemeral=True)
            return

        guild_conf = settings.ensure_guild_config(self.guild_id)
        if not access_control.can_use_action(interaction.user, guild_conf, "apply_sanction"):
            await interaction.response.send_message("⛔ Tu peux signaler, mais pas appliquer de sanction.", ephemeral=True)
            return

        embed = interaction.message.embeds[0] if interaction.message and interaction.message.embeds else None
        if embed is None:
            await interaction.response.send_message("❌ Alerte introuvable.", ephemeral=True)
            return

        footer_text = embed.footer.text or ""
        author_match = re.search(r"author=(\d+)", footer_text)
        if not author_match:
            await interaction.response.send_message("❌ Auteur cible introuvable.", ephemeral=True)
            return

        member = interaction.guild.get_member(int(author_match.group(1)))
        if member is None:
            await interaction.response.send_message("❌ Utilisateur introuvable ou absent du serveur.", ephemeral=True)
            return

        action_kind = action.get("kind", "")
        if not _has_discord_sanction_permission(interaction.user, action_kind):
            await interaction.response.send_message("⛔ Permission Discord insuffisante pour cette sanction.", ephemeral=True)
            return

        reason = f"Sanction '{action.get('label', action_kind)}' via Omni ({interaction.user})"
        try:
            if action_kind == "timeout":
                duration = max(1, int(action.get("duration_minutes", 60)))
                await member.timeout(discord.utils.utcnow() + timedelta(minutes=duration), reason=reason)
            elif action_kind == "kick":
                await member.kick(reason=reason)
            elif action_kind == "ban":
                await member.ban(reason=reason, delete_message_days=int(action.get("delete_message_days", 1)))
            else:
                await interaction.response.send_message("❌ Type de sanction inconnu.", ephemeral=True)
                return
        except discord.Forbidden:
            await interaction.response.send_message("❌ Permissions bot insuffisantes pour executer cette action.", ephemeral=True)
            return
        except Exception as exc:
            await interaction.response.send_message(f"❌ Echec de la sanction: {exc}", ephemeral=True)
            return

        embed.color = discord.Color.orange()
        embed.set_footer(text=f"{footer_text} | sanction={action.get('label', action_kind)}")
        for child in self.children:
            if getattr(child, "style", None) == discord.ButtonStyle.danger:
                child.disabled = True

        cats, score_max, _content_val = _extract_alert_values(embed)
        log_user_incident(
            interaction.guild.id,
            member,
            interaction.message,
            cats,
            score_max,
            action=f"Sanction: {action.get('label', action_kind)}",
        )
        await interaction.response.edit_message(embed=embed, view=self)


def build_alert_view(bot: commands.Bot, guild_id: int, message_url: str, guild_conf: dict) -> AlertActionsView:
    sanctions = []
    if guild_conf.get("sanction_suggestions_enabled", True):
        sanctions = [action for action in guild_conf.get("sanction_actions", []) if action.get("enabled", True)]
    return AlertActionsView(bot, guild_id, message_url, sanctions)


class FeedbackViews(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot


def setup(bot: commands.Bot):
    bot.add_cog(FeedbackViews(bot))
