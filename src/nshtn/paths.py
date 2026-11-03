"""Repository locations. ``NSHTN_CONFIG_DIR`` overrides the config root."""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def config_dir() -> Path:
    return Path(os.environ.get("NSHTN_CONFIG_DIR", REPO_ROOT / "configs"))


def domain_config_dir(domain: str) -> Path:
    return config_dir() / "domains" / domain
