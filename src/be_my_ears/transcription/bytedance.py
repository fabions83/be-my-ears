"""Transcrição com o modelo de piano da ByteDance (`piano_transcription`, Kong et al., 2021).

Usa o pacote `piano_transcription_inference` (versão fixada no `uv.lock`) com o checkpoint
"Note_pedal" do Zenodo, baixado e conferido por SHA-256 (`be_my_ears.models`). Roda na CPU.
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import io
from pathlib import Path

from be_my_ears.models import BYTEDANCE_PIANO, fetch_weights, require
from be_my_ears.notes import Note
from be_my_ears.transcription import notes_from_events


class ByteDancePianoTranscriber:
    def __init__(self, models_dir: Path) -> None:
        self._torch = require("torch")
        self._librosa = require("librosa")
        inference = require("piano_transcription_inference")
        config = require("piano_transcription_inference.config")
        self._sample_rate = int(config.sample_rate)
        checkpoint = fetch_weights(BYTEDANCE_PIANO, models_dir)
        # Com o checkpoint no lugar, o pacote não tenta baixar nada (ele só baixa se o arquivo
        # faltar ou for pequeno demais). O `torch.load` dele usa `weights_only` (padrão do
        # PyTorch ≥ 2.6), então o checkpoint não executa código ao carregar.
        with contextlib.redirect_stdout(io.StringIO()):
            self._model = inference.PianoTranscription(
                model_type="Note_pedal",
                checkpoint_path=str(checkpoint),
                device=self._torch.device("cpu"),
            )
        self._version = importlib.metadata.version("piano-transcription-inference")

    @property
    def name(self) -> str:
        return f"bytedance-piano-{self._version}"

    def transcribe(self, audio_path: Path) -> list[Note]:
        audio, _ = self._librosa.load(str(audio_path), sr=self._sample_rate, mono=True)
        with self._torch.inference_mode(), contextlib.redirect_stdout(io.StringIO()):
            result = self._model.transcribe(audio, None)
        return notes_from_events(
            (
                float(event["onset_time"]),
                float(event["offset_time"]),
                int(event["midi_note"]),
                float(event["velocity"]),
            )
            for event in result["est_note_events"]
        )
