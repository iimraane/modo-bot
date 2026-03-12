import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core import config, settings


def test_multi_guild_settings_persistence(tmp_path, monkeypatch):
    settings_file = tmp_path / "settings.json"
    settings_bak = tmp_path / "settings.json.bak"

    monkeypatch.setattr(config, "SETTINGS_FILE", str(settings_file))
    monkeypatch.setattr(config, "SETTINGS_BAK", str(settings_bak))

    settings.guild_settings.clear()
    first = settings.ensure_guild_config("111")
    second = settings.ensure_guild_config("222")

    first["gravity"] = 0.25
    first["excluded"].add(10)
    second["gravity"] = 0.90
    second["excluded_role_ids"].add(77)

    asyncio.run(settings.save_settings_async())

    settings.guild_settings.clear()
    loaded = settings.load_settings()

    assert loaded["111"]["gravity"] == 0.25
    assert 10 in loaded["111"]["excluded"]
    assert loaded["222"]["gravity"] == 0.90
    assert 77 in loaded["222"]["excluded_role_ids"]
