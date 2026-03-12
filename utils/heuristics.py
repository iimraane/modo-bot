# utils/heuristics.py
import re
import time
from typing import Dict, List, Tuple
from core import config, settings

# Global cache for compiled abbreviations
_abbrev_cache: Dict[str, List[Tuple[re.Pattern, str, float]]] = {}

# =========================
# === Abréviations/Regex ==
# =========================
def letters_abbrev_regex(abbr: str) -> str:
    """
    Transforme 'ntm' → r'(?i)\\bn+\\W*t+\\W*m+\\b'
    Tolère espaces/ponctuation entre lettres, casse insensible, lettres répétées.
    """
    a = re.sub(r"\s+", "", abbr or "")
    if not a:
        return r"$a"
    parts = [re.escape(ch) + r"+" if ch.isalpha() else re.escape(ch) for ch in a]
    body = r"\W*".join(parts)
    return rf"(?i)\b{body}\b"

def compile_guild_abbrev(g_id: str) -> List[Tuple[re.Pattern, str, float]]:
    print(f"[abbr] compile pour guild {g_id}")
    guild_settings = settings.guild_settings.setdefault(g_id, {})
    entries = guild_settings.get("lexicon", []) or []
    compiled: List[Tuple[re.Pattern, str, float]] = []
    
    for e in entries:
        abbr = (e.get("abbr") or "").strip()
        cat  = e.get("category") or "harassment"
        try:
            val = float(e.get("value", 0.0))
        except Exception:
            continue
        if not abbr or not (0.0 <= val <= 1.0):
            continue
            
        pattern = letters_abbrev_regex(abbr)
        try:
            rgx = re.compile(pattern, flags=re.UNICODE)
            compiled.append((rgx, cat, val))
        except re.error:
            print(f"[abbr] regex invalide ignorée: {pattern}")
            continue
            
    _abbrev_cache[g_id] = compiled
    print(f"[abbr] {len(compiled)} patterns compilés pour {g_id}")
    return compiled

def get_compiled_abbrev(g_id: str) -> List[Tuple[re.Pattern, str, float]]:
    cached = _abbrev_cache.get(g_id)
    return cached if cached is not None else compile_guild_abbrev(g_id)

def apply_abbrev_overrides(scores: Dict[str, float], text: str, g_id: str) -> Dict[str, float]:
    if not text:
        return scores
    compiled = get_compiled_abbrev(g_id)
    for rgx, cat, val in compiled:
        if rgx.search(text):
            old = scores.get(cat, 0.0)
            if val > old:
                print(f"[abbr] match {rgx.pattern} → {cat} max({old:.2f},{val:.2f})")
            scores[cat] = max(old, float(val))
    return scores

def upsert_feedback_rule(guild_settings_ref: dict, pattern: str, category: str, value: float, author_id: int):
    rules = guild_settings_ref.setdefault("feedback_rules", [])
    for r in rules:
        if r.get("pattern") == pattern and r.get("category") == category:
            print(f"[rules] update règle existante {category} /{pattern}/ → {value}")
            r["value"] = value
            r["author_id"] = author_id
            r["created_at"] = int(time.time())
            return
            
    print(f"[rules] ajout règle {category} /{pattern}/ → {value}")
    rules.append({
        "pattern": pattern, 
        "category": category, 
        "value": value,
        "author_id": author_id, 
        "created_at": int(time.time())
    })
    
    if len(rules) > config.FEEDBACK_RULES_MAX:
        del rules[: len(rules) - config.FEEDBACK_RULES_MAX]

def apply_feedback_overrides(scores: Dict[str, float], text: str, guild_settings_ref: dict) -> Dict[str, float]:
    rules = guild_settings_ref.get("feedback_rules", [])
    if not rules:
        return scores
        
    for rule in rules:
        pat = (rule.get("pattern") or "").strip()
        cat = rule.get("category")
        try:
            val = float(rule.get("value", 0.0))
        except Exception:
            continue
            
        if not pat or not cat:
            continue
            
        try:
            rgx = re.compile(pat, flags=re.UNICODE)
        except re.error:
            continue
            
        if rgx.search(text or ""):
            old = scores.get(cat, 0.0)
            if val > old:
                print(f"[feedback] /{pat}/ match → {cat} max({old:.2f},{val:.2f})")
            scores[cat] = max(old, val)
            
    return scores

# =========================
# ==== Heuristiques =======
# =========================
SAFE_SELF_PATTERNS = [
    r"\bje\s+suis\s+(b[eé]te|nul(le)?|con(ne)?)\b",
    r"\bchui\s+(b[eé]te|nul(le)?|con(ne)?)\b",
    r"\bjsuis\s+(b[eé]te|nul(le)?|con(ne)?)\b",
]

SECOND_PERSON_PATTERNS = [
    r"\btu\b", r"\btoi\b", r"\bvous\b", r"\bta\b", r"\bton\b", r"\btes\b",
    r"\bvotre\b", r"\bvos\b",
]

def is_self_derision(text: str, mentions_ids: List[int]) -> bool:
    t = text.lower()
    if mentions_ids:
        return False
    for pat in SAFE_SELF_PATTERNS:
        if re.search(pat, t):
            return True
    if re.search(r"\bje\s+suis\s+\w{1,20}\b", t) and not re.search("|".join(SECOND_PERSON_PATTERNS), t):
        return True
    return False

def has_target(text: str, mentions_ids: List[int]) -> bool:
    t = text.lower()
    if mentions_ids:
        return True
    if re.search("|".join(SECOND_PERSON_PATTERNS), t):
        return True
    if re.search(r"\bles\s+\w+|\bces\s+\w+", t):
        return True
    return False

def decide_trigger(scores: Dict[str, float], text: str, mentions_ids: List[int], guild_settings_ref: dict) -> Tuple[bool, List[str], float]:
    global_threshold = float(guild_settings_ref.get("gravity", 0.5))
    th = guild_settings_ref.get("category_thresholds", config.default_category_thresholds())

    def over(cat: str, default: float) -> bool:
        return scores.get(cat, 0.0) >= float(th.get(cat, default))

    harassment_score = max(scores.get("harassment", 0.0), scores.get("harassment/threatening", 0.0))
    trigger_harassment = False
    if harassment_score > 0:
        if is_self_derision(text, mentions_ids):
            trigger_harassment = harassment_score >= 0.95
        else:
            trigger_harassment = (over("harassment", 0.85) or over("harassment/threatening", 0.75)) and has_target(text, mentions_ids)

    trigger_hate       = over("hate", 0.50) or over("hate/threatening", 0.50)
    trigger_selfharm   = any(over(k, 0.50) for k in ["self-harm", "self-harm/intent", "self-harm/instructions"])
    trigger_illicit    = over("illicit", 0.60) or over("illicit/violent", 0.60)
    trigger_violence   = over("violence", 0.50) or over("violence/graphic", 0.50)
    trigger_sexual     = over("sexual", 0.50)

    trigger_global = any(
        v >= global_threshold
        for c, v in scores.items()
        if any(c.startswith(k) for k in config.KNOWN_PREFIXES)
        and not (c.startswith("harassment") and not trigger_harassment)
    )

    trigger = (
        trigger_harassment or trigger_hate or trigger_selfharm or
        trigger_illicit or trigger_violence or trigger_sexual or
        trigger_global
    )

    cats: List[str] = []
    if trigger:
        for c, v in scores.items():
            if (
                (c.startswith("harassment") and trigger_harassment) or
                (c.startswith("hate") and trigger_hate) or
                (c.startswith("self-harm") and trigger_selfharm) or
                (c.startswith("illicit") and trigger_illicit) or
                (c.startswith("violence") and trigger_violence) or
                (c.startswith("sexual") and trigger_sexual) or
                (v >= global_threshold and not any([
                    c.startswith("harassment"),
                    c.startswith("hate"),
                    c.startswith("self-harm"),
                    c.startswith("illicit"),
                    c.startswith("violence"),
                    c.startswith("sexual"),
                ]))
            ):
                if v >= 0.01:
                    cats.append(c)

    max_score = max(scores.values()) if scores else 0.0
    print(f"[decide] trigger={trigger} cats={sorted(set(cats))} max={max_score:.2f}")
    return trigger, sorted(set(cats)), max_score
