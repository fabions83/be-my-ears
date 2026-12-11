"""Candidatos da M1b com os modelos de verdade, num áudio sintético curto.

Rodam só onde o extra `models` está instalado e os pesos já estão no cache local
(`data/cache/models/` na raiz do repo), conferidos por SHA-256. Os testes não baixam pesos: no
CI, que não instala o extra (ADR-0012), eles são pulados.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest
import soundfile

from be_my_ears.download import is_verified
from be_my_ears.models import BYTEDANCE_PIANO, HTDEMUCS, Weights, require
from be_my_ears.notes import Note

ROOT = Path(__file__).resolve().parent.parent
RATE = 44100
# (onset, pitch): dó, mi e sol, meio segundo cada.
MELODY = [(0.5, 60), (1.0, 64), (1.5, 67)]


def models_dir() -> Path:
    return ROOT / "data" / "cache" / "models"


def needs(*modules: str, weights: Weights | None = None) -> pytest.MarkDecorator:
    missing = [m for m in modules if importlib.util.find_spec(m) is None]
    if weights is not None and not is_verified(
        models_dir() / weights.filename, weights.remote.sha256
    ):
        missing.append(weights.filename)
    return pytest.mark.skipif(bool(missing), reason=f"sem {missing} (uv sync --extra models)")


def tone(pitch: int, seconds: float) -> npt.NDArray[np.float64]:
    t = np.arange(int(seconds * RATE)) / RATE
    f0 = 440.0 * 2.0 ** ((pitch - 69) / 12)
    harmonics = sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 6))
    return harmonics * np.exp(-3.0 * t)


def write_melody(path: Path, seconds: float = 3.0) -> Path:
    audio = np.zeros(int(seconds * RATE))
    for onset, pitch in MELODY:
        start = int(onset * RATE)
        note = tone(pitch, 0.45)
        audio[start : start + len(note)] += note
    audio = 0.3 * audio / np.max(np.abs(audio))
    soundfile.write(path, np.stack([audio, audio], axis=1), RATE, subtype="PCM_16")
    return path


def onsets_by_pitch(notes: list[Note]) -> dict[int, float]:
    first: dict[int, float] = {}
    for n in notes:
        first.setdefault(n.pitch, n.onset)
    return first


@needs("basic_pitch", "onnxruntime")
def test_basic_pitch_finds_the_melody(tmp_path: Path) -> None:
    from be_my_ears.transcription.basic_pitch import BasicPitchTranscriber

    audio = write_melody(tmp_path / "melody.wav")
    transcriber = BasicPitchTranscriber()
    notes = transcriber.transcribe(audio)
    found = onsets_by_pitch(notes)
    for onset, pitch in MELODY:
        assert abs(found[pitch] - onset) < 0.05
    assert transcriber.transcribe(audio) == notes  # mesmo arquivo → mesmas notas


@needs("piano_transcription_inference", "torch", weights=BYTEDANCE_PIANO)
def test_bytedance_runs_and_is_deterministic(tmp_path: Path) -> None:
    from be_my_ears.transcription.bytedance import ByteDancePianoTranscriber

    audio = write_melody(tmp_path / "melody.wav")
    transcriber = ByteDancePianoTranscriber(models_dir())
    notes = transcriber.transcribe(audio)
    assert all(isinstance(n, Note) for n in notes)
    assert transcriber.transcribe(audio) == notes


@needs("demucs", "torch", weights=HTDEMUCS)
def test_demucs_writes_a_deterministic_stem(tmp_path: Path) -> None:
    from be_my_ears.separation.demucs import DemucsSeparator

    audio = write_melody(tmp_path / "melody.wav")
    separator = DemucsSeparator("htdemucs", "other", models_dir())
    assert separator.name == "htdemucs-other"
    first, rate = soundfile.read(separator.separate(audio, tmp_path / "1.wav"), always_2d=True)
    second, _ = soundfile.read(separator.separate(audio, tmp_path / "2.wav"), always_2d=True)
    assert rate == RATE
    assert first.shape == (3 * RATE, 2)
    assert np.array_equal(first, second)


@needs("basic_pitch", "resampy")
def test_basic_pitch_and_resampy_load_without_pkg_resources() -> None:
    # Import dinâmico: o CI roda o pyright sem o extra `models` (ADR-0012).
    require("basic_pitch.inference")  # o import quebrava sem o pkg_resources (BME-33)
    resampy = require("resampy")

    # O filtro padrão vem de um arquivo do pacote: é aí que o resampy < 0.4.3 usava o
    # `pkg_resources` (ADR-0017).
    signal = np.sin(2 * np.pi * 440.0 * np.arange(RATE) / RATE)
    resampled = np.asarray(resampy.resample(signal, RATE, 22050))
    assert resampled.shape == (22050,)
