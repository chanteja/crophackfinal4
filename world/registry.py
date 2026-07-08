"""
world/registry.py — the Country Pack registry (config discovery).

Scans ``config/packs/`` and loads every pack it finds. This is the mechanism
that makes new countries a *configuration* concern: drop a pack file in the
directory (or point ``WORLD_CONFIG_DIR`` at your own) and it is discovered on
load — no imports, no registration code, no redeploy of logic. ``reload`` picks
up changes at runtime.
"""

from __future__ import annotations

from typing import Optional

from world.config_loader import list_dir, load_file
from world.country_pack import CountryPack


class CountryRegistry:
    def __init__(self, config_dir: Optional[str] = None) -> None:
        self.config_dir = config_dir
        self._packs: dict[str, CountryPack] = {}
        self.errors: dict[str, str] = {}
        self.reload()

    def reload(self) -> int:
        self._packs.clear()
        self.errors.clear()
        for path in list_dir("packs", self.config_dir):
            try:
                pack = CountryPack.from_dict(load_file(path))
                self._packs[pack.code] = pack
            except Exception as exc:                      # a bad pack is skipped,
                self.errors[path.stem] = str(exc)         # never crashes the rest
        return len(self._packs)

    def get(self, code: str) -> Optional[CountryPack]:
        return self._packs.get(code.upper())

    def countries(self) -> list[str]:
        return sorted(self._packs.keys())

    def all(self) -> list[CountryPack]:
        return list(self._packs.values())
