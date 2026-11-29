# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Paths, the sidebar's own settings (the flags) and the suite settings (Ollama host + model)."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, fields
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import APP_NAME


def _xdg(var: str, default: str) -> Path:
    value = os.environ.get(var, "").strip()
    return Path(value) if value else Path.home() / default


def config_dir() -> Path:
    p = _xdg("XDG_CONFIG_HOME", ".config") / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def cache_dir() -> Path:
    p = _xdg("XDG_CACHE_HOME", ".cache") / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_file() -> Path:
    return config_dir() / "settings.json"


def log_file() -> Path:
    return cache_dir() / f"{APP_NAME}.log"


# Written by SKAI Manager and the setup wizard: the Ollama every Skorpion app uses.
SUITE_SETTINGS_FILE = _xdg("XDG_CONFIG_HOME", ".config") / "skorpion-suite" / "settings.json"
# Dark/light, shared with the launcher and SKAI Manager.
THEME_FILE = Path.home() / ".config" / "pylauncher_settings" / "theme_config.json"
DEFAULT_OLLAMA_HOST = "http://localhost:11434"


@dataclass
class Settings:
    """The sidebar's flags. Everything is off except reading file contents."""
    subfolders: bool = False      # SKAI may see and change the subfolders too
    read_contents: bool = True    # SKAI may read what is inside the files
    hidden_files: bool = False    # SKAI may see files whose name starts with "."
    allow_delete: bool = False    # SKAI may delete (always after a Yes/No popup)
    web_search: bool = False      # SKAI may search the web (DuckDuckGo)
    width: int = 400              # width of the sidebar in pixels

    @classmethod
    def load(cls) -> "Settings":
        try:
            data = json.loads(config_file().read_text(encoding="utf-8"))
            known = {f.name for f in fields(cls)}
            return cls(**{k: v for k, v in data.items() if k in known})
        except Exception:  # missing or damaged file: defaults
            return cls()

    def save(self) -> None:
        config_file().write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")


def suite_ollama() -> tuple[str, str]:
    """(host, model) from ~/.config/skorpion-suite/settings.json; model "" = automatic (most parameters)."""
    try:
        data = json.loads(SUITE_SETTINGS_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    host = str(data.get("ollama_host") or DEFAULT_OLLAMA_HOST).rstrip("/")
    return host, str(data.get("ollama_model") or "")


def load_theme() -> str:
    try:
        theme = json.loads(THEME_FILE.read_text(encoding="utf-8")).get("theme", "dark")
        return theme if theme in ("dark", "light") else "dark"
    except Exception:
        return "dark"


def setup_logging() -> None:
    root = logging.getLogger()
    if root.handlers:
        return
    fmt = logging.Formatter("%(asctime)s %(levelname)-8s %(name)s: %(message)s")
    root.setLevel(logging.INFO)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)
    try:
        fh = RotatingFileHandler(log_file(), maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        pass
