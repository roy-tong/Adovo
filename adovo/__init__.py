"""Adovo: Paid acquisition & storefront conversion verification (PACE kernel)."""
from __future__ import annotations

from pathlib import Path


def _read_version() -> str:
    version_file = Path(__file__).resolve().parent.parent / "VERSION"
    if version_file.is_file():
        return version_file.read_text(encoding="utf-8").strip()
    return "0.1.0"


__version__ = _read_version()

__all__ = ["__version__"]
