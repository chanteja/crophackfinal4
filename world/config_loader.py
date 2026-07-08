"""
world/config_loader.py — locate and load configuration.

Central resolver so every subsystem reads from the same place. The config
directory is (1) an explicit argument, else (2) ``$WORLD_CONFIG_DIR``, else
(3) the package's bundled ``config/``. Supports YAML and JSON transparently, so
Country Packs can be authored in whichever an operator prefers.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

try:
    import yaml
    _HAVE_YAML = True
except Exception:  # pragma: no cover
    _HAVE_YAML = False

_PKG_CONFIG = Path(__file__).resolve().parent / "config"


def config_dir(override: Optional[str] = None) -> Path:
    if override:
        return Path(override)
    env = os.getenv("WORLD_CONFIG_DIR")
    return Path(env) if env else _PKG_CONFIG


def load_file(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    if path.suffix in (".yaml", ".yml"):
        if not _HAVE_YAML:
            raise RuntimeError("PyYAML required to read YAML config")
        return yaml.safe_load(text)
    return json.loads(text)


def load(name: str, override: Optional[str] = None) -> Any:
    """Load a named config file (with or without extension) from the config dir."""
    d = config_dir(override)
    for cand in (d / name, d / f"{name}.yaml", d / f"{name}.yml", d / f"{name}.json"):
        if cand.exists():
            return load_file(cand)
    raise FileNotFoundError(f"config '{name}' not found in {d}")


def list_dir(subdir: str, override: Optional[str] = None) -> list[Path]:
    d = config_dir(override) / subdir
    if not d.exists():
        return []
    return sorted(p for p in d.iterdir()
                  if p.suffix in (".yaml", ".yml", ".json"))
