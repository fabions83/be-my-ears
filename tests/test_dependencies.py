"""Travas de dependência que o CI confere sem instalar o extra `models`."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def locked_version(name: str) -> tuple[int, ...]:
    """Parte numérica da versão no `uv.lock` (`0.4.3.post1` → `(0, 4, 3)`)."""
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    versions = [p["version"] for p in lock["package"] if p["name"] == name]
    assert len(versions) == 1, f"{name} aparece {len(versions)} vezes no uv.lock"
    release = re.match(r"\d+(?:\.\d+)*", versions[0])
    assert release is not None, f"versão de {name} sem parte numérica: {versions[0]}"
    return tuple(int(part) for part in release.group().split("."))


def test_resampy_does_not_need_pkg_resources() -> None:
    # O resampy < 0.4.3 importa o `pkg_resources`, que saiu do setuptools 81; o Basic Pitch
    # quebra no import (BME-33, ADR-0017).
    assert locked_version("resampy") >= (0, 4, 3)


def test_basic_pitch_is_the_version_the_resampy_override_was_checked_against() -> None:
    # O override do resampy passa por cima do `resampy<0.4.3` do Basic Pitch 0.4.0, que só usa o
    # resampy na sonificação. Outra versão do Basic Pitch pede revisar o override (ADR-0017).
    assert locked_version("basic-pitch") == (0, 4, 0)
