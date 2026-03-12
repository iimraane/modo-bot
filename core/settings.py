# core/settings.py
import json
import os
import shutil
import asyncio
from pathlib import Path
from typing import Dict, Any
from core import config

# Global state
guild_settings: Dict[str, dict] = {}
_settings_lock = asyncio.Lock()

def default_guild_config() -> dict:
    return {
        "alert_channel": None,
        "excluded": set(),
        "excluded_user_ids": set(),
        "excluded_role_ids": set(),
        "gravity": 0.5,
        "moderation_enabled": True,
        "sanction_suggestions_enabled": True,
        "category_thresholds": config.default_category_thresholds(),
        "feedback_rules": [],
        "lexicon": config.default_abbrev_lexicon(),
        "rule_lab_text": "",
        "rule_lab_channel": None,
        "rule_lab_summary": "",
        "rule_lab_keywords": [],
        "access_matrix": config.default_access_matrix(),
        "sanction_actions": config.default_sanction_actions(),
        "ai_rule_engine_enabled": True,
        "ai_feedback_autotune_enabled": True,
        "ai_feedback_batch_size": 5,
        "ai_feedback_processed_count": 0,
        "ai_last_threshold_note": "",
        "_schema_version": config.SCHEMA_VERSION,
    }

def ensure_guild_config(guild_id: int | str) -> dict:
    g_id = str(guild_id)
    conf = guild_settings.setdefault(g_id, default_guild_config())
    _prune_guild_caps(conf)
    conf.setdefault("_schema_version", config.SCHEMA_VERSION)
    return conf

def _prune_guild_caps(conf: dict) -> None:
    print("[settings] _prune_guild_caps pour conf…")
    defaults = default_guild_config()
    conf["excluded"] = set(conf.get("excluded", []))
    conf["excluded_user_ids"] = set(conf.get("excluded_user_ids", []))
    conf["excluded_role_ids"] = set(conf.get("excluded_role_ids", []))
    conf.setdefault("gravity", defaults["gravity"])
    conf.setdefault("moderation_enabled", defaults["moderation_enabled"])
    conf.setdefault("sanction_suggestions_enabled", defaults["sanction_suggestions_enabled"])
    conf.setdefault("category_thresholds", config.default_category_thresholds())
    conf.setdefault("feedback_rules", [])
    conf.setdefault("lexicon", config.default_abbrev_lexicon())
    conf.setdefault("rule_lab_text", defaults["rule_lab_text"])
    conf.setdefault("rule_lab_channel", defaults["rule_lab_channel"])
    conf.setdefault("rule_lab_summary", defaults["rule_lab_summary"])
    conf.setdefault("rule_lab_keywords", defaults["rule_lab_keywords"])
    conf.setdefault("access_matrix", config.default_access_matrix())
    conf.setdefault("sanction_actions", config.default_sanction_actions())
    conf.setdefault("ai_rule_engine_enabled", defaults["ai_rule_engine_enabled"])
    conf.setdefault("ai_feedback_autotune_enabled", defaults["ai_feedback_autotune_enabled"])
    conf.setdefault("ai_feedback_batch_size", defaults["ai_feedback_batch_size"])
    conf.setdefault("ai_feedback_processed_count", defaults["ai_feedback_processed_count"])
    conf.setdefault("ai_last_threshold_note", defaults["ai_last_threshold_note"])
    if not isinstance(conf.get("access_matrix"), dict):
        conf["access_matrix"] = config.default_access_matrix()
    for action_name, action_defaults in config.default_access_matrix().items():
        action_ref = conf["access_matrix"].setdefault(action_name, {})
        action_ref["user_ids"] = [int(x) for x in action_ref.get("user_ids", action_defaults["user_ids"]) if str(x).isdigit()]
        action_ref["role_ids"] = [int(x) for x in action_ref.get("role_ids", action_defaults["role_ids"]) if str(x).isdigit()]
    if not isinstance(conf.get("sanction_actions"), list):
        conf["sanction_actions"] = config.default_sanction_actions()
    if len(conf["feedback_rules"]) > config.FEEDBACK_RULES_MAX:
        conf["feedback_rules"] = conf["feedback_rules"][-config.FEEDBACK_RULES_MAX:]
    if len(conf["lexicon"]) > config.LEXICON_MAX:
        conf["lexicon"] = conf["lexicon"][-config.LEXICON_MAX:]

def _atomic_write_json(path: str, data: dict) -> None:
    print(f"[settings] _atomic_write_json -> {path}")
    p = Path(path)
    tmp = p.with_suffix(p.suffix + ".tmp")
    if p.exists():
        print("[settings] backup ->", config.SETTINGS_BAK)
        shutil.copy2(p, config.SETTINGS_BAK)
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)
    size = p.stat().st_size
    print(f"[settings] écrit {size} octets")
    
    if size > config.MAX_FILE_BYTES:
        print(f"[settings] fichier trop gros ({size}), reduction aux caps...")
        with p.open("r", encoding="utf-8") as f:
            all_data = json.load(f)
        for g_id, conf in all_data.items():
            _prune_guild_caps(conf)
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(all_data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)

def load_settings() -> Dict[str, dict]:
    print("[settings] load_settings()")
    def _load(path: str) -> Dict[str, dict]:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
            
    data = {}
    if Path(config.SETTINGS_FILE).exists():
        try:
            data = _load(config.SETTINGS_FILE)
            print("[settings] settings.json chargé")
        except Exception as e:
            print(f"[settings] Corruption detectee ({e}) -> tentative depuis .bak")
            if Path(config.SETTINGS_BAK).exists():
                try:
                    data = _load(config.SETTINGS_BAK)
                    shutil.copy2(config.SETTINGS_BAK, config.SETTINGS_FILE)
                    print("[settings] restauration OK depuis .bak")
                except Exception as e2:
                    print(f"[settings] backup illisible: {e2} -> reinit")
                    data = {}
            else:
                data = {}
                
    out: Dict[str, dict] = {}
    for g_id, conf in (data or {}).items():
        if not isinstance(conf, dict):
            print(f"[settings] conf invalide pour {g_id}, ignoré")
            continue
        _prune_guild_caps(conf)
        conf.setdefault("_schema_version", config.SCHEMA_VERSION)
        out[g_id] = conf
    print(f"[settings] guilds chargés: {list(out.keys())}")
    
    # Initialize global dictionary
    guild_settings.clear()
    guild_settings.update(out)
    return guild_settings

async def save_settings_async() -> None:
    async with _settings_lock:
        print("[settings] save_settings_async() lock acquis")
        to_save = {}
        for g_id, conf in guild_settings.items():
            copy = {
                "alert_channel": conf.get("alert_channel"),
                "excluded": list(conf.get("excluded", set())),
                "excluded_user_ids": list(conf.get("excluded_user_ids", set())),
                "excluded_role_ids": list(conf.get("excluded_role_ids", set())),
                "gravity": float(conf.get("gravity", 0.5)),
                "moderation_enabled": bool(conf.get("moderation_enabled", True)),
                "sanction_suggestions_enabled": bool(conf.get("sanction_suggestions_enabled", True)),
                "category_thresholds": conf.get("category_thresholds", config.default_category_thresholds()),
                "feedback_rules": conf.get("feedback_rules", []),
                "lexicon": conf.get("lexicon", config.default_abbrev_lexicon()),
                "rule_lab_text": conf.get("rule_lab_text", ""),
                "rule_lab_channel": conf.get("rule_lab_channel", None),
                "rule_lab_summary": conf.get("rule_lab_summary", ""),
                "rule_lab_keywords": conf.get("rule_lab_keywords", []),
                "access_matrix": conf.get("access_matrix", config.default_access_matrix()),
                "sanction_actions": conf.get("sanction_actions", config.default_sanction_actions()),
                "ai_rule_engine_enabled": bool(conf.get("ai_rule_engine_enabled", True)),
                "ai_feedback_autotune_enabled": bool(conf.get("ai_feedback_autotune_enabled", True)),
                "ai_feedback_batch_size": int(conf.get("ai_feedback_batch_size", 5)),
                "ai_feedback_processed_count": int(conf.get("ai_feedback_processed_count", 0)),
                "ai_last_threshold_note": conf.get("ai_last_threshold_note", ""),
                "_schema_version": conf.get("_schema_version", config.SCHEMA_VERSION),
            }
            if len(copy["feedback_rules"]) > config.FEEDBACK_RULES_MAX:
                copy["feedback_rules"] = copy["feedback_rules"][-config.FEEDBACK_RULES_MAX:]
            if len(copy["lexicon"]) > config.LEXICON_MAX:
                copy["lexicon"] = copy["lexicon"][-config.LEXICON_MAX:]
            to_save[g_id] = copy
        await asyncio.to_thread(_atomic_write_json, config.SETTINGS_FILE, to_save)
        print("[settings] save_settings_async() terminé")
