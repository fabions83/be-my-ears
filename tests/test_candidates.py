"""Candidatos da M1b sem os modelos: registro, composição e conversão de eventos."""

from __future__ import annotations

import math
import re
import tomllib
from pathlib import Path

import pytest

from be_my_ears import models
from be_my_ears.download import RemoteFile
from be_my_ears.eval.candidates import CANDIDATES, SeparatedTranscriber
from be_my_ears.notes import Note
from be_my_ears.transcription import notes_from_events


def test_candidate_packages_are_in_the_models_extra() -> None:
    """Cada pacote que vai no `context` é uma dependência do extra `models` (SPEC §4)."""
    pyproject = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    extra = {
        re.split(r"[=<>!~ ;\[]", spec, maxsplit=1)[0].lower()
        for spec in pyproject["project"]["optional-dependencies"]["models"]
    }
    for name, candidate in CANDIDATES.items():
        assert candidate.packages, name
        assert set(candidate.packages) <= extra, name
    assert {"demucs", "torch"} <= set(CANDIDATES["htdemucs-other+basic-pitch"].packages)


def test_registry_has_the_six_combinations() -> None:
    assert sorted(CANDIDATES) == [
        "basic-pitch",
        "bytedance-piano",
        "htdemucs-other+basic-pitch",
        "htdemucs-other+bytedance-piano",
        "htdemucs_6s-piano+basic-pitch",
        "htdemucs_6s-piano+bytedance-piano",
    ]


class FakeSeparator:
    name = "fake-sep"

    def __init__(self) -> None:
        self.calls: list[tuple[Path, Path]] = []

    def separate(self, audio_path: Path, out_path: Path) -> Path:
        self.calls.append((audio_path, out_path))
        out_path.write_bytes(b"stem")
        return out_path


class FakeTranscriber:
    name = "fake-tr"

    def __init__(self) -> None:
        self.seen: list[bytes] = []

    def transcribe(self, audio_path: Path) -> list[Note]:
        self.seen.append(audio_path.read_bytes())
        return [Note(0.0, 1.0, 60, 100)]


def test_separated_transcriber_transcribes_the_stem(tmp_path: Path) -> None:
    separator, transcriber = FakeSeparator(), FakeTranscriber()
    combo = SeparatedTranscriber(separator, transcriber)
    mix = tmp_path / "B.wav"
    assert combo.name == "fake-sep+fake-tr"
    assert combo.transcribe(mix) == [Note(0.0, 1.0, 60, 100)]
    assert transcriber.seen == [b"stem"]
    (source, stem), *_ = separator.calls
    assert source == mix
    assert not stem.exists()  # o stem temporário é apagado


def test_notes_from_events_cleans_model_output() -> None:
    events = [
        (1.0, 1.5, 64, 63.6),
        (-0.01, 0.2, 60, 0.2),  # onset negativo vira 0; velocity mínima é 1
        (2.0, 2.0, 62, 80.0),  # sem duração: fora
        (3.0, 3.5, 128, 80.0),  # pitch fora do MIDI: fora
        (4.0, math.inf, 62, 80.0),  # tempo não finito: fora
        (math.nan, 1.2, 62, 80.0),  # onset NaN: fora (não vira nota em 0 s)
        (5.0, 5.5, 67, 300.0),  # velocity limitada a 127
    ]
    assert notes_from_events(events) == [
        Note(0.0, 0.2, 60, 1),
        Note(1.0, 1.5, 64, 64),
        Note(5.0, 5.5, 67, 127),
    ]


def test_require_explains_how_to_install() -> None:
    with pytest.raises(models.MissingModelDependency, match="--extra models"):
        models.require("be_my_ears_modulo_que_nao_existe")


def test_fetch_weights_downloads_into_models_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[RemoteFile, Path]] = []

    def fake_download(remote: RemoteFile, dest: Path, *, log: bool = True) -> Path:
        calls.append((remote, dest))
        return dest

    monkeypatch.setattr(models, "download", fake_download)
    path = models.fetch_weights(models.HTDEMUCS, tmp_path)
    assert path == tmp_path / "demucs" / "955717e8-8726e21a.th"
    assert calls == [(models.HTDEMUCS.remote, path)]


@pytest.mark.parametrize("weights", [models.HTDEMUCS, models.HTDEMUCS_6S, models.BYTEDANCE_PIANO])
def test_weights_are_pinned(weights: models.Weights) -> None:
    remote = weights.remote
    assert len(remote.sha256) == 64
    assert remote.size > 0
    assert all(url.startswith("https://") for url in remote.urls)
    if weights.filename.startswith("demucs/"):
        # O nome do arquivo segue o formato do Demucs: os 8 primeiros dígitos do SHA-256.
        assert weights.filename.removesuffix(".th").endswith(remote.sha256[:8])
