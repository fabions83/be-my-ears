"""Candidatos da M1b: transcritores, sozinhos ou depois de uma separação (SPEC §6, ADR-0012).

Cada combinação vira um `Candidate` registrado na CLI do eval: a fábrica do `Transcriber` e os
pacotes do extra `models` que ela usa, cujas versões vão no `context` do resultado (SPEC §4). As
bibliotecas e os pesos só são carregados quando a fábrica é chamada, para que `bme-eval --help`
e o CI não precisem deles.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from be_my_ears.notes import Note
from be_my_ears.separation import Separator
from be_my_ears.transcription import Transcriber

TranscriberFactory = Callable[[Path], Transcriber]
SeparatorFactory = Callable[[Path], Separator]


class SeparatedTranscriber:
    """Separa o áudio e transcreve só o stem: a combinação separação → transcrição."""

    def __init__(self, separator: Separator, transcriber: Transcriber) -> None:
        self._separator = separator
        self._transcriber = transcriber

    @property
    def name(self) -> str:
        return f"{self._separator.name}+{self._transcriber.name}"

    def transcribe(self, audio_path: Path) -> list[Note]:
        with tempfile.TemporaryDirectory(prefix="bme-stem-") as tmp:
            stem = self._separator.separate(audio_path, Path(tmp) / "stem.wav")
            return self._transcriber.transcribe(stem)


@dataclass(frozen=True)
class Candidate:
    """Um candidato da CLI: a fábrica e os pacotes (nomes de distribuição) que ele usa."""

    factory: TranscriberFactory
    packages: tuple[str, ...]


@dataclass(frozen=True)
class _Part[F]:
    factory: F
    packages: tuple[str, ...]


def _basic_pitch(models_dir: Path) -> Transcriber:
    from be_my_ears.transcription.basic_pitch import BasicPitchTranscriber

    del models_dir  # os pesos vêm dentro do pacote
    return BasicPitchTranscriber()


def _bytedance(models_dir: Path) -> Transcriber:
    from be_my_ears.transcription.bytedance import ByteDancePianoTranscriber

    return ByteDancePianoTranscriber(models_dir)


def _demucs(model: str, stem: str) -> SeparatorFactory:
    def factory(models_dir: Path) -> Separator:
        from be_my_ears.separation.demucs import DemucsSeparator

        return DemucsSeparator(model, stem, models_dir)

    return factory


def _combine(separator: SeparatorFactory, transcriber: TranscriberFactory) -> TranscriberFactory:
    def factory(models_dir: Path) -> Transcriber:
        return SeparatedTranscriber(separator(models_dir), transcriber(models_dir))

    return factory


def _packages(*parts: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(sorted({p for part in parts for p in part}))


# O Basic Pitch lê o áudio com o librosa (que decodifica pelo audioread) e roda o modelo ONNX no
# onnxruntime; a ByteDance e o Demucs rodam no PyTorch.
_LIBROSA = ("audioread", "librosa")
_TRANSCRIBERS: dict[str, _Part[TranscriberFactory]] = {
    "basic-pitch": _Part(_basic_pitch, ("basic-pitch", *_LIBROSA, "onnxruntime")),
    "bytedance-piano": _Part(_bytedance, (*_LIBROSA, "piano-transcription-inference", "torch")),
}
_SEPARATORS: dict[str, _Part[SeparatorFactory]] = {
    "htdemucs-other": _Part(_demucs("htdemucs", "other"), ("demucs", "torch")),
    "htdemucs_6s-piano": _Part(_demucs("htdemucs_6s", "piano"), ("demucs", "torch")),
}

# Nome na CLI → candidato. Sem separação: só o nome do transcritor; com separação:
# `<separador>+<transcritor>` (ex.: `htdemucs-other+basic-pitch`).
CANDIDATES: dict[str, Candidate] = {
    **{name: Candidate(tr.factory, tr.packages) for name, tr in _TRANSCRIBERS.items()},
    **{
        f"{sep_name}+{tr_name}": Candidate(
            _combine(sep.factory, tr.factory), _packages(sep.packages, tr.packages)
        )
        for sep_name, sep in _SEPARATORS.items()
        for tr_name, tr in _TRANSCRIBERS.items()
    },
}
