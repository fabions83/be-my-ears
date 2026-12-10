"""Transcrição: áudio → lista de notas.

A interface `Transcriber` é o ponto onde os candidatos (M1b) se plugam no eval e, depois, no
pipeline. Ela só produz notas; não sabe de compassos nem de mãos (docs/architecture.md).
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from pathlib import Path
from typing import Protocol

from be_my_ears.notes import Note, sorted_notes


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


def notes_from_events(events: Iterable[tuple[float, float, int, float]]) -> list[Note]:
    """Converte eventos brutos de um modelo (onset, offset, pitch, velocity) em notas.

    A velocity é arredondada e limitada a 1-127; onsets negativos viram 0. Eventos com tempo não
    finito, sem duração (offset ≤ onset) ou com pitch fora de 0-127 são descartados: não são
    notas tocáveis. O resultado sai na ordem canônica (`sorted_notes`).
    """
    notes: list[Note] = []
    for onset, offset, pitch, velocity in events:
        if not (math.isfinite(onset) and math.isfinite(offset)):
            continue
        start = max(0.0, float(onset))
        end = float(offset)
        if end <= start:
            continue
        if not 0 <= pitch <= 127:
            continue
        vel = round(velocity) if math.isfinite(velocity) else 1
        notes.append(Note(start, end, int(pitch), min(127, max(1, vel))))
    return sorted_notes(notes)
