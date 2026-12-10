"""Candidatos da M1b: transcritores, sozinhos ou depois de uma separação (SPEC §6, ADR-0011).

Cada combinação vira um `Transcriber` registrado na CLI do eval. As bibliotecas e os pesos só são
carregados quando a fábrica é chamada, para que `bme-eval --help` e o CI não precisem deles.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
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


_TRANSCRIBERS: dict[str, TranscriberFactory] = {
    "basic-pitch": _basic_pitch,
    "bytedance-piano": _bytedance,
}
_SEPARATORS: dict[str, SeparatorFactory] = {
    "htdemucs-other": _demucs("htdemucs", "other"),
    "htdemucs_6s-piano": _demucs("htdemucs_6s", "piano"),
}

# Nome na CLI → fábrica. Sem separação: só o nome do transcritor; com separação:
# `<separador>+<transcritor>` (ex.: `htdemucs-other+basic-pitch`).
CANDIDATES: dict[str, TranscriberFactory] = {
    **_TRANSCRIBERS,
    **{
        f"{sep_name}+{tr_name}": _combine(sep, tr)
        for sep_name, sep in _SEPARATORS.items()
        for tr_name, tr in _TRANSCRIBERS.items()
    },
}
