# utils/openai_client.py
import aiohttp
from aiohttp import ClientTimeout
import asyncio
import json
import random
import re
from typing import List, Dict, Optional
from core import config

HTTP_SESSION: Optional[aiohttp.ClientSession] = None
_request_lock = asyncio.Lock()
_last_request_time = 0.0

async def _ensure_http_session():
    global HTTP_SESSION
    if HTTP_SESSION is None or HTTP_SESSION.closed:
        print("[http] création ClientSession…")
        HTTP_SESSION = aiohttp.ClientSession(timeout=ClientTimeout(total=config.HTTP_TIMEOUT_SEC))

async def _rate_limit_wait():
    """Ensure we don't exceed OPENAI_RPM_LIMIT (e.g. 500 RPM).
    500 requests / 60 seconds = 1 request every 0.12 seconds minimum spacing.
    """
    global _last_request_time
    min_interval = 60.0 / config.OPENAI_RPM_LIMIT
    
    async with _request_lock:
        now = asyncio.get_event_loop().time()
        elapsed = now - _last_request_time
        if elapsed < min_interval:
            await asyncio.sleep(min_interval - elapsed)
        _last_request_time = asyncio.get_event_loop().time()

async def call_omni_moderation(inputs: List[dict]) -> Optional[dict]:
    await _ensure_http_session()
    await _rate_limit_wait()
    
    api_key = config.get_openai_api_key()
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    
    # Format payload correctly
    if len(inputs) == 1 and inputs[0].get("type") == "text":
        payload = {"model": config.OMNI_MODEL, "input": inputs[0]["text"]}
    else:
        payload = {"model": config.OMNI_MODEL, "input": inputs}
        
    for attempt in range(config.HTTP_MAX_RETRIES):
        try:
            print(f"[OpenAI] POST moderations (tentative {attempt+1}/{config.HTTP_MAX_RETRIES})")
            async with HTTP_SESSION.post(config.OMNI_ENDPOINT, headers=headers, json=payload) as resp:
                txt = await resp.text()
                print(f"[OpenAI] HTTP {resp.status} body_len={len(txt)}")
                if resp.status == 200:
                    return json.loads(txt)
                elif resp.status == 429:
                    print(f"[OpenAI] Rate limit (429) hit!")
        except asyncio.TimeoutError:
            print("[OpenAI] timeout")
        except Exception as e:
            print(f"[OpenAI] HTTP Error: {e}")
            
        delay = config.HTTP_RETRY_BASE_DELAY * (2 ** attempt) + random.random() * 0.2
        print(f"[OpenAI] retry dans {delay:.2f}s…")
        await asyncio.sleep(delay)
        
    print("[OpenAI] ❌ échec après retries")
    return None

async def call_json_chat(model: str, system_prompt: str, user_prompt: str) -> Optional[dict]:
    await _ensure_http_session()
    await _rate_limit_wait()

    api_key = config.get_openai_api_key()
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }

    for attempt in range(config.HTTP_MAX_RETRIES):
        try:
            print(f"[OpenAI] POST chat.completions (tentative {attempt+1}/{config.HTTP_MAX_RETRIES})")
            async with HTTP_SESSION.post(config.CHAT_COMPLETIONS_ENDPOINT, headers=headers, json=payload) as resp:
                txt = await resp.text()
                print(f"[OpenAI] HTTP {resp.status} body_len={len(txt)}")
                if resp.status == 200:
                    data = json.loads(txt)
                    message = (((data.get("choices") or [{}])[0]).get("message") or {}).get("content", "{}")
                    cleaned = (message or "").strip()
                    if cleaned.startswith("```"):
                        match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
                        if match:
                            cleaned = match.group(1)
                    return json.loads(cleaned)
                if resp.status == 429:
                    print("[OpenAI] Rate limit (429) hit!")
        except asyncio.TimeoutError:
            print("[OpenAI] timeout")
        except Exception as e:
            print(f"[OpenAI] HTTP Error: {e}")

        delay = config.HTTP_RETRY_BASE_DELAY * (2 ** attempt) + random.random() * 0.2
        print(f"[OpenAI] retry dans {delay:.2f}s...")
        await asyncio.sleep(delay)

    print("[OpenAI] echec chat completions apres retries")
    return None

def extract_scores_from_first_result(result: dict) -> Dict[str, float]:
    if not result or not result.get("results"):
        return {}
    res0 = result["results"][0]
    out = {k: float(v) for k, v in (res0.get("category_scores") or {}).items()}
    print(f"[scores] maxi: {max(out.values()) if out else 0:.2f}")
    return out

async def close_session():
    global HTTP_SESSION
    if HTTP_SESSION and not HTTP_SESSION.closed:
        await HTTP_SESSION.close()
        print("[http] HTTP session fermée")
