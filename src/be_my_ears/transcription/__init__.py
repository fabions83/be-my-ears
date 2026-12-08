"""Transcrição: áudio → lista de notas.

A interface `Transcriber` é o ponto onde os candidatos (M1b) se plugam no eval e, depois, no
pipeline. Ela só produz notas; não sabe de compassos nem de mãos (docs/architecture.md).
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from be_my_ears.notes import Note


class Transcriber(Protocol):
    """Converte um arquivo de áudio em notas.

    `audio_path` aponta para um WAV (no eval: 44,1 kHz, estéreo, PCM 16 bits). A implementação
    devolve as notas com tempos em segundos a partir do início do arquivo. Mesmo arquivo →
    mesmas notas (SPEC §4).
    """

    @property
    def name(self) -> str:
        """Identificador estável, com versão do modelo quando houver (ex.: `basic-pitch-0.4`)."""
        ...

    def transcribe(self, audio_path: Path) -> list[Note]: ...
