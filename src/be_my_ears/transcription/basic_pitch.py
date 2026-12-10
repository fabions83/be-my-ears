"""Transcrição com o Basic Pitch (Spotify), agnóstico a instrumento.

Usa o modelo ONNX que vem no pacote `basic-pitch` (versão fixada no `uv.lock`), com o
onnxruntime na CPU, e os limiares padrão do Basic Pitch 0.4.0. O pacote pede TensorFlow < 2.15.1,
que não existe para o Python 3.12; por isso os runtimes TensorFlow, Core ML e TFLite ficam fora
da instalação (ADR-0011).
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import io
from pathlib import Path

from be_my_ears.models import require
from be_my_ears.notes import Note
from be_my_ears.transcription import notes_from_events

# Nome do modelo ONNX dentro do pacote (`basic_pitch/saved_models/icassp_2022/`).
ONNX_MODEL = "nmp.onnx"


class BasicPitchTranscriber:
    def __init__(self) -> None:
        package = require("basic_pitch")
        self._inference = require("basic_pitch.inference")
        model_path = Path(str(package.__file__)).parent / "saved_models" / "icassp_2022"
        self._model = self._inference.Model(model_path / ONNX_MODEL)
        self._version = importlib.metadata.version("basic-pitch")

    @property
    def name(self) -> str:
        return f"basic-pitch-{self._version}"

    def transcribe(self, audio_path: Path) -> list[Note]:
        # O Basic Pitch imprime uma linha por arquivo; não polui a saída do eval.
        with contextlib.redirect_stdout(io.StringIO()):
            _, _, events = self._inference.predict(audio_path, self._model)
        return notes_from_events(
            (float(start), float(end), int(pitch), 127.0 * float(amplitude))
            for start, end, pitch, amplitude, _ in events
        )
