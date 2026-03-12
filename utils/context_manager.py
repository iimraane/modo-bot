# utils/context_manager.py
import time
from collections import deque
from typing import Dict, Deque, Any, List
import discord
from core import config

# Store channel contexts in memory
channel_context: Dict[int, Deque[Dict[str, Any]]] = {}

def ctx_deque_for(channel_id: int) -> Deque[Dict[str, Any]]:
    dq = channel_context.get(channel_id)
    if dq is None:
        dq = deque(maxlen=config.CTX_MAX_ITEMS)
        channel_context[channel_id] = dq
        print(f"[ctx] init deque pour channel {channel_id}")
    return dq

def prune_context(channel_id: int) -> None:
    dq = ctx_deque_for(channel_id)
    now = time.time()
    removed = 0
    while dq and (now - dq[0]["ts"] > config.CTX_TTL_SECONDS):
        dq.popleft()
        removed += 1
    if removed:
        print(f"[ctx] prune {removed} entrées (ch={channel_id})")

def add_message_to_context(message: discord.Message) -> Dict[str, Any]:
    entry = {
        "ts": time.time(),
        "author": f"{message.author.name}#{getattr(message.author, 'discriminator', '0')}",
        "text": (message.content or "").replace("\n", " ").strip(),
        "image_urls": [
            att.url for att in message.attachments
            if any(att.filename.lower().endswith(ext) for ext in [".png", ".jpg", ".jpeg", ".gif", ".webp"])
        ]
    }
    dq = ctx_deque_for(message.channel.id)
    dq.append(entry)
    print(f"[ctx] add entry (ch={message.channel.id}) text_len={len(entry['text'])} imgs={len(entry['image_urls'])}")
    return entry

def build_context_text_only(message: discord.Message) -> str:
    prune_context(message.channel.id)
    dq = ctx_deque_for(message.channel.id)
    lines = [f"[{ent['author']}] {ent['text']}".strip() for ent in dq if ent.get("text")]
    joined = "\n".join(lines)
    if len(joined) > config.CTX_MAX_TEXT_CHARS:
        while lines and len("\n".join(lines)) > config.CTX_MAX_TEXT_CHARS:
            lines.pop(0)
        joined = "\n".join(lines)
        
    guild_name = message.guild.name if message.guild else "Direct Message"
    guild_id = message.guild.id if message.guild else "0"
    
    meta = [
        f"Guild: {guild_name} ({guild_id})",
        f"Channel: #{message.channel.name} ({message.channel.id})",
    ]
    block = "=== META ===\n" + "\n".join(meta) + "\n=== CONTEXT ===\n" + (joined if joined else "[none]") + "\n=== END ==="
    print(f"[ctx] build_context_text_only len={len(block)}")
    return block

def build_inputs_current(message: discord.Message) -> list[dict]:
    author = f"{message.author.name}#{getattr(message.author, 'discriminator', '0')}"
    text = (message.content or "").strip() or "[no text]"
    inputs = [{"type": "text", "text": f"[{author}] {text}"}]
    
    for att in message.attachments:
        if any(att.filename.lower().endswith(ext) for ext in [".png", ".jpg", ".jpeg", ".gif", ".webp"]):
            inputs.append({"type": "image_url", "image_url": {"url": att.url}})
            
    print(f"[inputs] msg text_len={len(text)} images={len(inputs)-1}")
    return inputs
