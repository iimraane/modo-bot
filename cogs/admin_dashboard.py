import json
import traceback
from pathlib import Path

import discord
from discord.ext import commands

from core import config, settings
from utils import access_control, learning_engine
from utils.runtime_logger import log_event, log_exception, notify_issue_webhook


def _truncate(text: str, limit: int = 400) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _bool_chip(value: bool) -> str:
    return "ON" if value else "OFF"


def _channel_label(bot: commands.Bot, channel_id: int | None) -> str:
    if not channel_id:
        return "Non defini"
    channel = bot.get_channel(channel_id)
    return channel.mention if channel else f"`{channel_id}`"


def _feedback_entries_sync(guild_id: int) -> list[dict]:
    path = learning_engine.feedback_file_path(guild_id)
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    return data if isinstance(data, list) else []


def _format_sanctions(conf: dict) -> str:
    lines = []
    for action in conf.get("sanction_actions", []):
        kind = action.get("kind", "?")
        if kind == "timeout":
            details = f"{action.get('duration_minutes', 60)} min"
        elif kind == "ban":
            details = f"delete {action.get('delete_message_days', 1)}j"
        else:
            details = "-"
        status = "actif" if action.get("enabled", True) else "off"
        lines.append(f"`{action.get('label', action.get('id', kind))}` | {kind} | {details} | {status}")
    return "\n".join(lines) if lines else "Aucune proposition de sanction."


def _format_thresholds(conf: dict) -> str:
    thresholds = conf.get("category_thresholds", {})
    return "\n".join(
        f"`{key}` -> `{float(thresholds.get(key, 0.0)):.2f}`"
        for key, _label in config.CATEGORY_CHOICES
    )


def build_dashboard_embed(
    bot: commands.Bot,
    guild: discord.Guild,
    current_channel: discord.abc.GuildChannel | None,
    page: str,
    notice: str | None = None,
) -> discord.Embed:
    conf = settings.ensure_guild_config(guild.id)
    feedback_entries = _feedback_entries_sync(guild.id)
    excluded_channels = [ch.mention for ch in guild.text_channels if ch.id in conf.get("excluded", set())]
    current_state = "Aucun salon"
    if isinstance(current_channel, discord.TextChannel):
        current_state = f"{current_channel.mention} | {'exclu' if current_channel.id in conf.get('excluded', set()) else 'surveille'}"

    colors = {
        "overview": discord.Color.blurple(),
        "coverage": discord.Color.teal(),
        "access": discord.Color.dark_gold(),
        "thresholds": discord.Color.gold(),
        "learning": discord.Color.green(),
    }
    titles = {
        "overview": "Dashboard admin | Vue generale",
        "coverage": "Dashboard admin | Couverture",
        "access": "Dashboard admin | Acces",
        "thresholds": "Dashboard admin | Seuils IA",
        "learning": "Dashboard admin | Apprentissage",
    }

    embed = discord.Embed(
        title=titles.get(page, "Dashboard admin"),
        description="Console principale du bot. Toute la configuration passe ici.",
        color=colors.get(page, discord.Color.blurple()),
    )
    embed.set_author(name=guild.name, icon_url=guild.icon.url if guild.icon else None)

    if page == "overview":
        embed.add_field(
            name="Etat global",
            value=(
                f"Moderation: `{_bool_chip(conf.get('moderation_enabled', True))}`\n"
                f"Sanctions proposees: `{_bool_chip(conf.get('sanction_suggestions_enabled', True))}`\n"
                f"IA Rule Lab: `{_bool_chip(conf.get('ai_rule_engine_enabled', True))}`\n"
                f"IA feedback: `{_bool_chip(conf.get('ai_feedback_autotune_enabled', True))}`"
            ),
            inline=True,
        )
        embed.add_field(
            name="Canaux",
            value=(
                f"Alertes: {_channel_label(bot, conf.get('alert_channel'))}\n"
                f"Rule Lab: {_channel_label(bot, conf.get('rule_lab_channel'))}\n"
                f"Salon courant: {current_state}"
            ),
            inline=True,
        )
        embed.add_field(name="Sanctions configurables", value=_format_sanctions(conf), inline=False)

    elif page == "coverage":
        embed.add_field(
            name="Exclusions salons",
            value=", ".join(excluded_channels[:15]) if excluded_channels else "Aucun",
            inline=False,
        )
        embed.add_field(
            name="Exclusions utilisateurs",
            value=access_control.format_mentions(guild, list(conf.get("excluded_user_ids", set())), "user"),
            inline=False,
        )
        embed.add_field(
            name="Exclusions roles",
            value=access_control.format_mentions(guild, list(conf.get("excluded_role_ids", set())), "role"),
            inline=False,
        )
        embed.set_footer(text="Tu peux exclure salons, membres ou roles, et definir les canaux systeme depuis cette page.")

    elif page == "access":
        matrix = conf.get("access_matrix", {})
        embed.add_field(
            name="Commande !admin",
            value=(
                f"Users: {access_control.format_mentions(guild, matrix.get('admin_command', {}).get('user_ids', []), 'user')}\n"
                f"Roles: {access_control.format_mentions(guild, matrix.get('admin_command', {}).get('role_ids', []), 'role')}"
            ),
            inline=False,
        )
        embed.add_field(
            name="Action Signaler une erreur",
            value=(
                f"Users: {access_control.format_mentions(guild, matrix.get('report_error', {}).get('user_ids', []), 'user')}\n"
                f"Roles: {access_control.format_mentions(guild, matrix.get('report_error', {}).get('role_ids', []), 'role')}"
            ),
            inline=False,
        )
        embed.add_field(
            name="Action Appliquer une sanction",
            value=(
                f"Users: {access_control.format_mentions(guild, matrix.get('apply_sanction', {}).get('user_ids', []), 'user')}\n"
                f"Roles: {access_control.format_mentions(guild, matrix.get('apply_sanction', {}).get('role_ids', []), 'role')}"
            ),
            inline=False,
        )
        embed.set_footer(text="Si une liste est vide, le comportement retombe sur le role staff/admin natif.")

    elif page == "thresholds":
        embed.add_field(
            name="Pilotage IA",
            value=(
                f"Gravity: `{float(conf.get('gravity', 0.5)):.2f}`\n"
                f"Derniere note IA: {_truncate(conf.get('ai_last_threshold_note', '') or 'Aucune note.', 250)}"
            ),
            inline=False,
        )
        embed.add_field(name="Seuils actifs", value=_format_thresholds(conf), inline=False)
        embed.add_field(
            name="Rule Lab resume",
            value=_truncate(conf.get("rule_lab_summary", "") or "Aucun resume IA.", 500),
            inline=False,
        )

    elif page == "learning":
        recent = []
        for entry in feedback_entries[-3:]:
            recent.append(
                f"`{entry.get('corrected_category', '?')}` -> `{float(entry.get('corrected_threshold', 0.0)):.2f}` | {_truncate(entry.get('message_content', ''), 80)}"
            )
        embed.add_field(
            name="Memoire feedback",
            value=(
                f"Fichier: `{learning_engine.feedback_file_path(guild.id)}`\n"
                f"Erreurs stockees: `{len(feedback_entries)}`\n"
                f"Batch IA: `{int(conf.get('ai_feedback_batch_size', 5))}`\n"
                f"Deja traitees par IA: `{int(conf.get('ai_feedback_processed_count', 0))}`"
            ),
            inline=False,
        )
        embed.add_field(
            name="Dernieres erreurs",
            value="\n".join(recent) if recent else "Aucune erreur signalee pour le moment.",
            inline=False,
        )
        keywords = conf.get("rule_lab_keywords", [])
        embed.add_field(
            name="Mots-cles Rule Lab",
            value=", ".join(f"`{item}`" for item in keywords[:20]) if keywords else "Aucun",
            inline=False,
        )

    if notice:
        embed.add_field(name="Derniere action", value=notice, inline=False)
    return embed


class DashboardFloatModal(discord.ui.Modal):
    def __init__(self, view: "AdminDashboardView", key: str, title: str, label: str, current_value: float):
        self.dashboard_view = view
        self.key = key
        self.input_value = discord.ui.InputText(
            label=label,
            value=f"{current_value:.2f}",
            max_length=6,
            required=True,
        )
        super().__init__(self.input_value, title=title, timeout=300)

    async def _handle_submit(self, interaction: discord.Interaction):
        try:
            try:
                value = float((self.input_value.value or "").strip())
            except Exception:
                await interaction.response.send_message("❌ Valeur invalide.", ephemeral=True)
                return
            if not 0.0 <= value <= 1.0:
                await interaction.response.send_message("❌ La valeur doit etre entre 0.0 et 1.0.", ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True)
            conf = settings.ensure_guild_config(self.dashboard_view.guild_id)
            conf[self.key] = value
            await settings.save_settings_async()
            await self.dashboard_view.redraw(notice=f"✅ `{self.key}` -> `{value:.2f}`")
            await interaction.followup.send(f"✅ `{self.key}` -> `{value:.2f}`", ephemeral=True)
        except Exception as exc:
            print(f"[dashboard_float_modal] {type(exc).__name__}: {exc}")
            traceback.print_exc()
            log_exception("dashboard_float_modal", exc, guild_id=self.dashboard_view.guild_id)
            await notify_issue_webhook("dashboard_float_modal", exc, guild_id=self.dashboard_view.guild_id)
            if interaction.response.is_done():
                await interaction.followup.send("❌ Erreur lors de la mise a jour. Regarde la console du bot.", ephemeral=True)
            else:
                await interaction.response.send_message("❌ Erreur lors de la mise a jour. Regarde la console du bot.", ephemeral=True)

    async def callback(self, interaction: discord.Interaction):
        await self._handle_submit(interaction)

    async def on_submit(self, interaction: discord.Interaction):
        await self._handle_submit(interaction)


class DashboardTextModal(discord.ui.Modal):
    def __init__(
        self,
        view: "AdminDashboardView",
        title: str,
        label: str,
        initial_text: str,
        placeholder: str,
        on_submit_callback,
    ):
        self.dashboard_view = view
        self.editor = discord.ui.InputText(
            label=label,
            style=discord.InputTextStyle.paragraph,
            value=initial_text[:1800],
            max_length=1900,
            required=False,
            placeholder=placeholder,
        )
        self._on_submit_callback = on_submit_callback
        super().__init__(self.editor, title=title, timeout=300)

    async def _handle_submit(self, interaction: discord.Interaction):
        try:
            await self._on_submit_callback(interaction, self.editor.value or "")
        except Exception as exc:
            print(f"[dashboard_text_modal] {type(exc).__name__}: {exc}")
            traceback.print_exc()
            log_exception("dashboard_text_modal", exc, guild_id=self.dashboard_view.guild_id)
            await notify_issue_webhook("dashboard_text_modal", exc, guild_id=self.dashboard_view.guild_id)
            if interaction.response.is_done():
                await interaction.followup.send("❌ Erreur lors de la mise a jour texte. Regarde la console du bot.", ephemeral=True)
            else:
                await interaction.response.send_message("❌ Erreur lors de la mise a jour texte. Regarde la console du bot.", ephemeral=True)

    async def callback(self, interaction: discord.Interaction):
        await self._handle_submit(interaction)

    async def on_submit(self, interaction: discord.Interaction):
        await self._handle_submit(interaction)


class DashboardThresholdModal(discord.ui.Modal):
    def __init__(self, view: "AdminDashboardView", category: str, current_value: float):
        self.dashboard_view = view
        self.category = category
        self.input_value = discord.ui.InputText(
            label=f"Seuil pour {category}",
            value=f"{current_value:.2f}",
            max_length=6,
            required=True,
        )
        super().__init__(self.input_value, title=f"Modifier {category}", timeout=300)

    async def _handle_submit(self, interaction: discord.Interaction):
        try:
            try:
                value = float((self.input_value.value or "").strip())
            except Exception:
                await interaction.response.send_message("❌ Valeur invalide.", ephemeral=True)
                return
            if not 0.0 <= value <= 1.0:
                await interaction.response.send_message("❌ Le seuil doit etre entre 0.0 et 1.0.", ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True)
            conf = settings.ensure_guild_config(self.dashboard_view.guild_id)
            conf.setdefault("category_thresholds", config.default_category_thresholds())[self.category] = value
            await settings.save_settings_async()
            await self.dashboard_view.redraw(notice=f"✅ `{self.category}` -> `{value:.2f}`")
            await interaction.followup.send(f"✅ `{self.category}` -> `{value:.2f}`", ephemeral=True)
        except Exception as exc:
            print(f"[dashboard_threshold_modal] {type(exc).__name__}: {exc}")
            traceback.print_exc()
            log_exception("dashboard_threshold_modal", exc, guild_id=self.dashboard_view.guild_id)
            await notify_issue_webhook("dashboard_threshold_modal", exc, guild_id=self.dashboard_view.guild_id)
            if interaction.response.is_done():
                await interaction.followup.send("❌ Erreur lors de la mise a jour du seuil. Regarde la console du bot.", ephemeral=True)
            else:
                await interaction.response.send_message("❌ Erreur lors de la mise a jour du seuil. Regarde la console du bot.", ephemeral=True)

    async def callback(self, interaction: discord.Interaction):
        await self._handle_submit(interaction)

    async def on_submit(self, interaction: discord.Interaction):
        await self._handle_submit(interaction)


class ThresholdCategorySelect(discord.ui.Select):
    def __init__(self, view: "AdminDashboardView"):
        options = [discord.SelectOption(label=label, value=key) for key, label in config.CATEGORY_CHOICES]
        super().__init__(
            placeholder="Choisir une categorie a regler",
            min_values=1,
            max_values=1,
            options=options,
            row=1,
        )
        self.dashboard_view = view

    async def callback(self, interaction: discord.Interaction):
        conf = settings.ensure_guild_config(self.dashboard_view.guild_id)
        category = self.values[0]
        current = float(conf.get("category_thresholds", {}).get(category, 0.5))
        await interaction.response.send_modal(DashboardThresholdModal(self.dashboard_view, category, current))


class DashboardPageSelect(discord.ui.Select):
    def __init__(self, view: "AdminDashboardView"):
        options = [
            discord.SelectOption(label="Vue generale", value="overview", emoji="📊", default=view.page == "overview"),
            discord.SelectOption(label="Couverture", value="coverage", emoji="🧭", default=view.page == "coverage"),
            discord.SelectOption(label="Acces", value="access", emoji="🔐", default=view.page == "access"),
            discord.SelectOption(label="Seuils IA", value="thresholds", emoji="🎚️", default=view.page == "thresholds"),
            discord.SelectOption(label="Apprentissage", value="learning", emoji="🧠", default=view.page == "learning"),
        ]
        super().__init__(
            placeholder="Choisir une section du dashboard",
            min_values=1,
            max_values=1,
            options=options,
            row=0,
        )
        self.dashboard_view = view

    async def callback(self, interaction: discord.Interaction):
        self.dashboard_view.page = self.values[0]
        await self.dashboard_view.refresh(interaction)


class AdminDashboardView(discord.ui.View):
    def __init__(self, bot: commands.Bot, guild_id: int, channel_id: int | None, page: str = "overview"):
        super().__init__(timeout=None)
        self.bot = bot
        self.guild_id = guild_id
        self.channel_id = channel_id
        self.page = page
        self.message: discord.Message | None = None
        self._build_items()

    @property
    def guild(self) -> discord.Guild | None:
        return self.bot.get_guild(self.guild_id)

    @property
    def current_channel(self) -> discord.abc.GuildChannel | None:
        if not self.channel_id:
            return None
        return self.bot.get_channel(self.channel_id)

    def bind_message(self, message: discord.Message) -> None:
        self.message = message

    def _action_button(self, label: str, style: discord.ButtonStyle, row: int, callback) -> None:
        button = discord.ui.Button(label=label, style=style, row=row)
        button.callback = callback
        self.add_item(button)

    def _build_items(self) -> None:
        self.clear_items()
        self.add_item(DashboardPageSelect(self))
        if self.page == "thresholds":
            self.add_item(ThresholdCategorySelect(self))
            self._build_threshold_buttons()
        elif self.page == "coverage":
            self._build_coverage_buttons()
        elif self.page == "access":
            self._build_access_buttons()
        elif self.page == "learning":
            self._build_learning_buttons()
        else:
            self._build_overview_buttons()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("❌ Interaction reservee au serveur.", ephemeral=True)
            return False
        conf = settings.ensure_guild_config(self.guild_id)
        if not access_control.can_use_action(interaction.user, conf, "admin_command"):
            await interaction.response.send_message("⛔ Tu n'as pas acces au dashboard admin.", ephemeral=True)
            return False
        return True

    async def refresh(self, interaction: discord.Interaction | None = None, notice: str | None = None, send_ephemeral: bool = False) -> None:
        guild = self.guild
        if guild is None:
            if interaction:
                await interaction.response.send_message("❌ Serveur introuvable.", ephemeral=True)
            return
        self._build_items()
        embed = build_dashboard_embed(self.bot, guild, self.current_channel, self.page, notice=notice)

        if interaction and getattr(interaction, "message", None) and self.message and interaction.message.id == self.message.id and not send_ephemeral:
            await interaction.response.edit_message(embed=embed, view=self)
            self.message = interaction.message
            return

        if self.message is not None:
            await self.message.edit(embed=embed, view=self)
        if interaction and send_ephemeral:
            if interaction.response.is_done():
                await interaction.followup.send(notice or "✅ Dashboard mis a jour.", ephemeral=True)
            else:
                await interaction.response.send_message(notice or "✅ Dashboard mis a jour.", ephemeral=True)

    async def redraw(self, notice: str | None = None) -> None:
        guild = self.guild
        if guild is None or self.message is None:
            return
        self._build_items()
        embed = build_dashboard_embed(self.bot, guild, self.current_channel, self.page, notice=notice)
        await self.message.edit(embed=embed, view=self)

    def _build_overview_buttons(self) -> None:
        async def toggle_moderation(interaction: discord.Interaction):
            conf = settings.ensure_guild_config(self.guild_id)
            conf["moderation_enabled"] = not conf.get("moderation_enabled", True)
            await settings.save_settings_async()
            await self.refresh(interaction, notice=f"Moderation -> `{_bool_chip(conf['moderation_enabled'])}`")

        async def toggle_sanctions(interaction: discord.Interaction):
            conf = settings.ensure_guild_config(self.guild_id)
            conf["sanction_suggestions_enabled"] = not conf.get("sanction_suggestions_enabled", True)
            await settings.save_settings_async()
            await self.refresh(interaction, notice=f"Sanctions proposees -> `{_bool_chip(conf['sanction_suggestions_enabled'])}`")

        async def toggle_rule_ai(interaction: discord.Interaction):
            conf = settings.ensure_guild_config(self.guild_id)
            conf["ai_rule_engine_enabled"] = not conf.get("ai_rule_engine_enabled", True)
            await settings.save_settings_async()
            await self.refresh(interaction, notice=f"IA Rule Lab -> `{_bool_chip(conf['ai_rule_engine_enabled'])}`")

        async def toggle_feedback_ai(interaction: discord.Interaction):
            conf = settings.ensure_guild_config(self.guild_id)
            conf["ai_feedback_autotune_enabled"] = not conf.get("ai_feedback_autotune_enabled", True)
            await settings.save_settings_async()
            await self.refresh(interaction, notice=f"IA feedback -> `{_bool_chip(conf['ai_feedback_autotune_enabled'])}`")

        async def refresh_only(interaction: discord.Interaction):
            await self.refresh(interaction, notice="Dashboard actualise.")

        self._action_button("Moderation", discord.ButtonStyle.primary, 2, toggle_moderation)
        self._action_button("Sanctions", discord.ButtonStyle.primary, 2, toggle_sanctions)
        self._action_button("IA Rule Lab", discord.ButtonStyle.secondary, 3, toggle_rule_ai)
        self._action_button("IA Feedback", discord.ButtonStyle.secondary, 3, toggle_feedback_ai)
        self._action_button("Actualiser", discord.ButtonStyle.success, 4, refresh_only)

    def _build_coverage_buttons(self) -> None:
        async def alert_here(interaction: discord.Interaction):
            if not isinstance(interaction.channel, discord.TextChannel):
                await interaction.response.send_message("❌ Action reservee a un salon texte.", ephemeral=True)
                return
            conf = settings.ensure_guild_config(self.guild_id)
            conf["alert_channel"] = interaction.channel.id
            await settings.save_settings_async()
            self.channel_id = interaction.channel.id
            await self.refresh(interaction, notice=f"Salon d'alertes -> {interaction.channel.mention}")

        async def rule_lab_here(interaction: discord.Interaction):
            if not isinstance(interaction.channel, discord.TextChannel):
                await interaction.response.send_message("❌ Action reservee a un salon texte.", ephemeral=True)
                return
            conf = settings.ensure_guild_config(self.guild_id)
            conf["rule_lab_channel"] = interaction.channel.id
            await settings.save_settings_async()
            self.channel_id = interaction.channel.id
            await self.refresh(interaction, notice=f"Rule Lab -> {interaction.channel.mention}")

        async def toggle_channel(interaction: discord.Interaction):
            if not isinstance(interaction.channel, discord.TextChannel):
                await interaction.response.send_message("❌ Action reservee a un salon texte.", ephemeral=True)
                return
            conf = settings.ensure_guild_config(self.guild_id)
            excluded = conf.setdefault("excluded", set())
            if interaction.channel.id in excluded:
                excluded.remove(interaction.channel.id)
                notice = f"{interaction.channel.mention} est maintenant surveille."
            else:
                excluded.add(interaction.channel.id)
                notice = f"{interaction.channel.mention} est maintenant exclu."
            await settings.save_settings_async()
            self.channel_id = interaction.channel.id
            await self.refresh(interaction, notice=notice)

        async def edit_excluded_users(interaction: discord.Interaction):
            conf = settings.ensure_guild_config(self.guild_id)
            current = "\n".join(str(item) for item in conf.get("excluded_user_ids", set()))

            async def apply(inter: discord.Interaction, raw_text: str):
                conf_ref = settings.ensure_guild_config(self.guild_id)
                conf_ref["excluded_user_ids"] = set(access_control.parse_id_input(raw_text))
                await settings.save_settings_async()
                await self.refresh(inter, notice="Liste des utilisateurs exclus mise a jour.", send_ephemeral=True)

            await interaction.response.send_modal(
                DashboardTextModal(self, "Utilisateurs exclus", "IDs ou mentions utilisateurs", current, "Ex: 123456789 ou @membre", apply)
            )

        async def edit_excluded_roles(interaction: discord.Interaction):
            conf = settings.ensure_guild_config(self.guild_id)
            current = "\n".join(str(item) for item in conf.get("excluded_role_ids", set()))

            async def apply(inter: discord.Interaction, raw_text: str):
                conf_ref = settings.ensure_guild_config(self.guild_id)
                conf_ref["excluded_role_ids"] = set(access_control.parse_id_input(raw_text))
                await settings.save_settings_async()
                await self.refresh(inter, notice="Liste des roles exclus mise a jour.", send_ephemeral=True)

            await interaction.response.send_modal(
                DashboardTextModal(self, "Roles exclus", "IDs ou mentions roles", current, "Ex: 123456789 ou @Moderateur", apply)
            )

        self._action_button("Alertes ici", discord.ButtonStyle.primary, 2, alert_here)
        self._action_button("Rule Lab ici", discord.ButtonStyle.primary, 2, rule_lab_here)
        self._action_button("Inclure/Exclure salon", discord.ButtonStyle.secondary, 3, toggle_channel)
        self._action_button("Utilisateurs exclus", discord.ButtonStyle.secondary, 3, edit_excluded_users)
        self._action_button("Roles exclus", discord.ButtonStyle.secondary, 4, edit_excluded_roles)

    def _build_access_buttons(self) -> None:
        async def edit_action_scope(interaction: discord.Interaction, action_name: str, title: str):
            conf = settings.ensure_guild_config(self.guild_id)
            matrix = conf.setdefault("access_matrix", config.default_access_matrix())
            current = matrix.setdefault(action_name, {"user_ids": [], "role_ids": []})
            initial = (
                "# Users\n"
                + "\n".join(str(item) for item in current.get("user_ids", []))
                + "\n# Roles\n"
                + "\n".join(str(item) for item in current.get("role_ids", []))
            )

            async def apply(inter: discord.Interaction, raw_text: str):
                chunks = raw_text.split("# Roles")
                users_part = chunks[0].replace("# Users", "")
                roles_part = chunks[1] if len(chunks) > 1 else ""
                conf_ref = settings.ensure_guild_config(self.guild_id)
                target = conf_ref.setdefault("access_matrix", config.default_access_matrix()).setdefault(action_name, {"user_ids": [], "role_ids": []})
                target["user_ids"] = access_control.parse_id_input(users_part)
                target["role_ids"] = access_control.parse_id_input(roles_part)
                await settings.save_settings_async()
                await self.refresh(inter, notice=f"Acces `{action_name}` mis a jour.", send_ephemeral=True)

            await interaction.response.send_modal(
                DashboardTextModal(
                    self,
                    title,
                    "Users puis Roles",
                    initial,
                    "Utilise des IDs ou mentions. Laisse vide pour revenir au comportement par defaut.",
                    apply,
                )
            )

        async def edit_admin_access(interaction: discord.Interaction):
            await edit_action_scope(interaction, "admin_command", "Acces commande !admin")

        async def edit_report_access(interaction: discord.Interaction):
            await edit_action_scope(interaction, "report_error", "Acces signaler une erreur")

        async def edit_sanction_access(interaction: discord.Interaction):
            await edit_action_scope(interaction, "apply_sanction", "Acces appliquer une sanction")

        self._action_button("Acces !admin", discord.ButtonStyle.primary, 2, edit_admin_access)
        self._action_button("Acces signalement", discord.ButtonStyle.secondary, 3, edit_report_access)
        self._action_button("Acces sanctions", discord.ButtonStyle.danger, 4, edit_sanction_access)

    def _build_threshold_buttons(self) -> None:
        async def edit_gravity(interaction: discord.Interaction):
            conf = settings.ensure_guild_config(self.guild_id)
            await interaction.response.send_modal(
                DashboardFloatModal(self, "gravity", "Modifier gravity", "Gravity globale", float(conf.get("gravity", 0.5)))
            )

        async def reset_thresholds(interaction: discord.Interaction):
            conf = settings.ensure_guild_config(self.guild_id)
            conf["category_thresholds"] = config.default_category_thresholds()
            await settings.save_settings_async()
            await self.refresh(interaction, notice="Seuils reinitialises.")

        async def sync_rule_lab(interaction: discord.Interaction):
            await interaction.response.defer(ephemeral=True)
            conf = settings.ensure_guild_config(self.guild_id)
            result = await learning_engine.sync_rule_lab_with_ai(conf)
            await settings.save_settings_async()
            await self.refresh()
            await interaction.followup.send(result.get("reason", "Synchronisation terminee."), ephemeral=True)

        async def sync_feedback(interaction: discord.Interaction):
            await interaction.response.defer(ephemeral=True)
            conf = settings.ensure_guild_config(self.guild_id)
            result = await learning_engine.force_autotune_feedback(self.guild_id, conf)
            await self.refresh()
            await interaction.followup.send(result.get("reason", "Autotune termine."), ephemeral=True)

        self._action_button("Gravity", discord.ButtonStyle.primary, 2, edit_gravity)
        self._action_button("Reset seuils", discord.ButtonStyle.secondary, 2, reset_thresholds)
        self._action_button("Sync Rule Lab IA", discord.ButtonStyle.secondary, 3, sync_rule_lab)
        self._action_button("Sync feedback IA", discord.ButtonStyle.success, 3, sync_feedback)

    def _build_learning_buttons(self) -> None:
        async def edit_sanctions(interaction: discord.Interaction):
            conf = settings.ensure_guild_config(self.guild_id)
            lines = []
            for action in conf.get("sanction_actions", []):
                value = action.get("duration_minutes", action.get("delete_message_days", 0))
                enabled = "on" if action.get("enabled", True) else "off"
                lines.append(f"{action.get('label', '')}|{action.get('kind', '')}|{value}|{enabled}")
            initial = "\n".join(lines)

            async def apply(inter: discord.Interaction, raw_text: str):
                parsed = []
                for index, line in enumerate(raw_text.splitlines()):
                    line = line.strip()
                    if not line:
                        continue
                    parts = [part.strip() for part in line.split("|")]
                    if len(parts) < 4:
                        continue
                    label, kind, value_raw, enabled_raw = parts[:4]
                    entry = {"id": f"{kind}_{index}", "label": label, "kind": kind, "enabled": enabled_raw.lower() != "off"}
                    if kind == "timeout":
                        entry["duration_minutes"] = max(1, int(value_raw or "60"))
                    elif kind == "ban":
                        entry["delete_message_days"] = max(0, min(7, int(value_raw or "1")))
                    parsed.append(entry)
                if not parsed:
                    parsed = config.default_sanction_actions()
                conf_ref = settings.ensure_guild_config(self.guild_id)
                conf_ref["sanction_actions"] = parsed
                await settings.save_settings_async()
                await self.refresh(inter, notice="Catalogue de sanctions mis a jour.", send_ephemeral=True)

            await interaction.response.send_modal(
                DashboardTextModal(self, "Catalogue de sanctions", "Une ligne = label|kind|value|on/off", initial, "Ex: Mute 1h|timeout|60|on", apply)
            )

        async def edit_batch(interaction: discord.Interaction):
            conf = settings.ensure_guild_config(self.guild_id)

            async def apply(inter: discord.Interaction, raw_text: str):
                try:
                    value = max(1, min(50, int((raw_text or "").strip() or "5")))
                except Exception:
                    await inter.response.send_message("❌ Batch invalide.", ephemeral=True)
                    return
                conf_ref = settings.ensure_guild_config(self.guild_id)
                conf_ref["ai_feedback_batch_size"] = value
                await settings.save_settings_async()
                await self.refresh(inter, notice=f"Batch IA feedback -> `{value}`", send_ephemeral=True)

            await interaction.response.send_modal(
                DashboardTextModal(self, "Batch IA feedback", "Nombre d'erreurs avant reajustement IA", str(int(conf.get("ai_feedback_batch_size", 5))), "Ex: 5", apply)
            )

        async def show_errors(interaction: discord.Interaction):
            entries = _feedback_entries_sync(self.guild_id)
            if not entries:
                await interaction.response.send_message("Aucune erreur enregistree.", ephemeral=True)
                return
            lines = []
            for entry in entries[-10:]:
                lines.append(
                    f"`{entry.get('corrected_category', '?')}` -> `{float(entry.get('corrected_threshold', 0.0)):.2f}` | {_truncate(entry.get('message_url', ''), 70)}"
                )
            await interaction.response.send_message("Dernieres erreurs:\n" + "\n".join(lines), ephemeral=True)

        async def clear_errors(interaction: discord.Interaction):
            path = learning_engine.feedback_file_path(self.guild_id)
            if Path(path).exists():
                Path(path).unlink()
            conf = settings.ensure_guild_config(self.guild_id)
            conf["ai_feedback_processed_count"] = 0
            await settings.save_settings_async()
            await self.refresh(interaction, notice="Memoire feedback videe.")

        async def refresh_only(interaction: discord.Interaction):
            await self.refresh(interaction, notice="Dashboard actualise.")

        self._action_button("Sanctions", discord.ButtonStyle.primary, 2, edit_sanctions)
        self._action_button("Batch IA", discord.ButtonStyle.secondary, 2, edit_batch)
        self._action_button("Voir erreurs", discord.ButtonStyle.secondary, 3, show_errors)
        self._action_button("Vider erreurs", discord.ButtonStyle.danger, 3, clear_errors)
        self._action_button("Actualiser", discord.ButtonStyle.success, 4, refresh_only)


class AdminDashboard(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="admin", aliases=["dashboard"])
    @commands.cooldown(1, config.COMMAND_COOLDOWN_SEC, commands.BucketType.user)
    async def admin_dashboard(self, ctx: commands.Context):
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            await ctx.send("❌ Commande reservee a un serveur.")
            return
        conf = settings.ensure_guild_config(ctx.guild.id)
        if not access_control.can_use_action(ctx.author, conf, "admin_command"):
            await ctx.send("⛔ Tu n'as pas acces au dashboard admin.")
            return
        view = AdminDashboardView(self.bot, ctx.guild.id, ctx.channel.id, "overview")
        embed = build_dashboard_embed(self.bot, ctx.guild, ctx.channel, "overview")
        message = await ctx.send(embed=embed, view=view)
        view.bind_message(message)


def setup(bot: commands.Bot):
    bot.add_cog(AdminDashboard(bot))
