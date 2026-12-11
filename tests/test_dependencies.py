"""Travas de dependência que o CI confere sem instalar o extra `models`."""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def locked_version(name: str) -> tuple[int, ...]:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    versions = [p["version"] for p in lock["package"] if p["name"] == name]
    assert len(versions) == 1, f"{name} aparece {len(versions)} vezes no uv.lock"
    return tuple(int(part) for part in versions[0].split("."))


def test_resampy_does_not_need_pkg_resources() -> None:
    # O resampy < 0.4.3 importa o `pkg_resources`, que saiu do setuptools 81; o Basic Pitch
    # quebra no import (BME-33, ADR-0017).
    assert locked_version("resampy") >= (0, 4, 3)
