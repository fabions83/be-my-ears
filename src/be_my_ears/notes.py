"""Lista de notas: o contrato central entre as etapas do pipeline (docs/architecture.md)."""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TypeGuard, cast


@dataclass(frozen=True, order=True)
class Note:
    """Uma nota transcrita ou de gabarito.

    `onset` e `offset` em segundos a partir do início do áudio; `pitch` é o número MIDI (0-127);
    `velocity` vai de 1 a 127.
    """

    onset: float
    offset: float
    pitch: int
    velocity: int

    def __post_init__(self) -> None:
        if not 0 <= self.pitch <= 127:
            raise ValueError(f"pitch fora de 0-127: {self.pitch}")
        if not 1 <= self.velocity <= 127:
            raise ValueError(f"velocity fora de 1-127: {self.velocity}")
        if not (math.isfinite(self.onset) and math.isfinite(self.offset)):
            raise ValueError(f"tempo não finito: {self.onset}, {self.offset}")
        if self.onset < 0:
            raise ValueError(f"onset negativo: {self.onset}")
        if self.offset <= self.onset:
            raise ValueError(f"offset ({self.offset}) não é maior que o onset ({self.onset})")


def sorted_notes(notes: Iterable[Note]) -> list[Note]:
    """Ordena por onset, pitch, offset e velocity (ordem canônica, para saídas estáveis)."""
    return sorted(notes, key=lambda n: (n.onset, n.pitch, n.offset, n.velocity))


def notes_to_json(notes: Sequence[Note]) -> str:
    rows = [[n.onset, n.offset, n.pitch, n.velocity] for n in sorted_notes(notes)]
    return json.dumps({"columns": ["onset", "offset", "pitch", "velocity"], "notes": rows}) + "\n"


def notes_from_json(text: str) -> list[Note]:
    data: object = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("JSON de notas precisa ser um objeto")
    rows = _as_list(cast(dict[str, object], data).get("notes"), "'notes'")
    notes: list[Note] = []
    for raw in rows:
        row = _as_list(raw, "nota")
        if len(row) != 4:
            raise ValueError(f"nota malformada: {row!r}")
        onset, offset, pitch, velocity = row
        if not (_is_number(onset) and _is_number(offset)):
            raise ValueError(f"nota malformada: {row!r}")
        if not (_is_int(pitch) and _is_int(velocity)):
            raise ValueError(f"nota malformada: {row!r}")
        notes.append(Note(float(onset), float(offset), pitch, velocity))
    return notes


def _as_list(value: object, what: str) -> list[object]:
    if not isinstance(value, list):
        raise ValueError(f"{what} precisa ser uma lista")
    return cast(list[object], value)


def _is_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> TypeGuard[int | float]:
    return isinstance(value, int | float) and not isinstance(value, bool)


def write_notes(path: Path, notes: Sequence[Note]) -> None:
    path.write_text(notes_to_json(notes), encoding="utf-8")


def read_notes(path: Path) -> list[Note]:
    return notes_from_json(path.read_text(encoding="utf-8"))
