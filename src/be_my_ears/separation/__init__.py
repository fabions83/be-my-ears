"""Separação de fontes: mix → stem com o teclado.

A interface `Separator` é o ponto onde os candidatos de separação (M1b) se plugam. Ela só grava
o stem escolhido; não transcreve (docs/architecture.md).
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol


class Separator(Protocol):
    """Isola a parte de teclado de um arquivo de áudio.

    `separate` lê `audio_path` e grava em `out_path` um WAV com o stem escolhido, na taxa de
    amostragem do modelo e com a mesma duração do original. Mesmo arquivo → mesmo stem (SPEC §4).
    """

    @property
    def name(self) -> str:
        """Identificador estável, com modelo e stem (ex.: `htdemucs-other`)."""
        ...

    def separate(self, audio_path: Path, out_path: Path) -> Path: ...
