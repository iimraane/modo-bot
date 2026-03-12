# core/config.py
import os
from collections import namedtuple
from dotenv import load_dotenv

load_dotenv(override=True)

# Environment variable getters
def get_discord_token() -> str:
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        print("[boot] ❌ DISCORD_TOKEN manquant dans l'environnement")
    return token or ""

def get_openai_api_key() -> str:
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        print("[boot] ❌ OPENAI_API_KEY manquant dans l'environnement")
    return key or ""

def get_error_webhook_url() -> str:
    url = os.getenv("ERROR_WEBHOOK_URL")
    if not url:
        print("[boot] ⚠️ ERROR_WEBHOOK_URL manquant dans l'environnement (Alerte debug désactivée)")
    return url or ""

# General Constants
SETTINGS_FILE = "settings.json"
SETTINGS_BAK = "settings.json.bak"
SCHEMA_VERSION = 2
MAX_FILE_BYTES = 1_000_000_000_000_000_000  # ≈ 1 EB (practically unlimited for now)
COMMAND_COOLDOWN_SEC = 2
FEEDBACK_MEMORY_DIR = "feedback_memory"

# HTTP / OpenAI Constants
OMNI_ENDPOINT = "https://api.openai.com/v1/moderations"
OMNI_MODEL = "omni-moderation-latest"
CHAT_COMPLETIONS_ENDPOINT = "https://api.openai.com/v1/chat/completions"
RULES_MODEL = "gpt-4o-mini"
HTTP_TIMEOUT_SEC = 10
HTTP_MAX_RETRIES = 3
HTTP_RETRY_BASE_DELAY = 0.5
OPENAI_RPM_LIMIT = 500  # Requests Per Minute allowed

# Context Memory Constants
CTX_MAX_ITEMS = 150
CTX_TTL_SECONDS = 30 * 60
CTX_MAX_TEXT_CHARS = 9000
CTX_MAX_IMAGES = 12

# Limits for settings
FEEDBACK_RULES_MAX = 800
LEXICON_MAX = 800

# Categories available in UI dropdowns
CATEGORY_CHOICES = [
    ("harassment", "Harassment"),
    ("harassment/threatening", "Harassment (Threatening)"),
    ("hate", "Hate"),
    ("hate/threatening", "Hate (Threatening)"),
    ("self-harm", "Self-harm"),
    ("self-harm/intent", "Self-harm (Intent)"),
    ("self-harm/instructions", "Self-harm (Instructions)"),
    ("illicit", "Illicit"),
    ("illicit/violent", "Illicit (Violent)"),
    ("violence", "Violence"),
    ("violence/graphic", "Graphic Violence"),
    ("sexual", "Sexual"),
]

KNOWN_PREFIXES = ("harassment", "hate", "self-harm", "illicit", "violence", "sexual")

def default_category_thresholds() -> dict[str, float]:
    return {
        "harassment": 0.85,
        "harassment/threatening": 0.75,
        "hate": 0.50,
        "hate/threatening": 0.50,
        "self-harm": 0.50,
        "self-harm/intent": 0.50,
        "self-harm/instructions": 0.50,
        "illicit": 0.60,
        "illicit/violent": 0.60,
        "violence": 0.50,
        "violence/graphic": 0.50,
        "sexual": 0.50,
    }

def default_abbrev_lexicon() -> list[dict]:
    return [
        {"abbr": "tg",    "category": "harassment", "value": 0.85},
        {"abbr": "ftg",   "category": "harassment", "value": 0.90},
        {"abbr": "frtg",  "category": "harassment", "value": 0.90},
        {"abbr": "frmtg", "category": "harassment", "value": 0.95},
        {"abbr": "ntm",   "category": "harassment", "value": 0.95},
        {"abbr": "fdp",   "category": "harassment", "value": 0.90},
    ]

# Settings shortcuts
ADD_DEFAULT_CATEGORY = "harassment"
ADD_DEFAULT_VALUE = 0.99

def default_sanction_actions() -> list[dict]:
    return [
        {
            "id": "timeout_60",
            "label": "Mute 1h",
            "kind": "timeout",
            "duration_minutes": 60,
            "enabled": True,
        },
        {
            "id": "kick",
            "label": "Kick",
            "kind": "kick",
            "enabled": True,
        },
        {
            "id": "ban",
            "label": "Ban",
            "kind": "ban",
            "delete_message_days": 1,
            "enabled": True,
        },
    ]

def default_access_matrix() -> dict[str, dict[str, list[int]]]:
    return {
        "admin_command": {"user_ids": [], "role_ids": []},
        "report_error": {"user_ids": [], "role_ids": []},
        "apply_sanction": {"user_ids": [], "role_ids": []},
    }
