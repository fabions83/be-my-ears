"""Transcritor "oráculo": devolve o gabarito do trecho. Serve para validar o harness (F1 = 1,0)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from be_my_ears.notes import Note


class OracleTranscriber:
    """Não ouve o áudio: procura as notas do gabarito pelo caminho do arquivo."""

    def __init__(self, references: Mapping[Path, Sequence[Note]]) -> None:
        self._references = {path.resolve(): list(notes) for path, notes in references.items()}

    @property
    def name(self) -> str:
        return "oracle"

    def transcribe(self, audio_path: Path) -> list[Note]:
        try:
            return list(self._references[audio_path.resolve()])
        except KeyError:
            raise ValueError(f"o oráculo não conhece {audio_path}") from None
