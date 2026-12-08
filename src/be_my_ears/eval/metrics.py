"""F1 de notas (SPEC §5.1): onset ±50 ms, pitch exato, sem offset, via `mir_eval.transcription`."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import mir_eval
import numpy as np
import numpy.typing as npt

from be_my_ears.notes import Note

ONSET_TOLERANCE = 0.05  # segundos
# Notas são números MIDI inteiros: com tolerância de 50 cents, só o pitch exato casa.
PITCH_TOLERANCE_CENTS = 50.0


@dataclass(frozen=True)
class Scores:
    precision: float
    recall: float
    f1: float


def _arrays(notes: Sequence[Note]) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    intervals = np.array([[n.onset, n.offset] for n in notes], dtype=np.float64).reshape(-1, 2)
    hz = 440.0 * 2.0 ** ((np.array([n.pitch for n in notes], dtype=np.float64) - 69.0) / 12.0)
    return intervals, hz


def note_scores(reference: Sequence[Note], estimate: Sequence[Note]) -> Scores:
    """Precisão, revocação e F1 de notas de um trecho."""
    if not reference:
        raise ValueError("gabarito vazio: o F1 não é definido")
    if not estimate:
        return Scores(0.0, 0.0, 0.0)
    ref_intervals, ref_hz = _arrays(reference)
    est_intervals, est_hz = _arrays(estimate)
    precision, recall, f1, _ = mir_eval.transcription.precision_recall_f1_overlap(
        ref_intervals,
        ref_hz,
        est_intervals,
        est_hz,
        onset_tolerance=ONSET_TOLERANCE,
        pitch_tolerance=PITCH_TOLERANCE_CENTS,
        offset_ratio=None,
    )
    return Scores(float(precision), float(recall), float(f1))


def mean_scores(scores: Sequence[Scores]) -> Scores:
    """Média por trecho (cada trecho pesa igual, como no MIREX)."""
    if not scores:
        raise ValueError("nenhum trecho para agregar")
    n = len(scores)
    return Scores(
        precision=sum(s.precision for s in scores) / n,
        recall=sum(s.recall for s in scores) / n,
        f1=sum(s.f1 for s in scores) / n,
    )
