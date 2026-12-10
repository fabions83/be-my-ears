"""Separação com o Demucs v4 (`htdemucs` e `htdemucs_6s`), pesos fixados por SHA-256.

Roda na CPU e sem `shifts` (o deslocamento aleatório que o CLI do Demucs aplica por padrão),
para que o mesmo áudio gere o mesmo stem (SPEC §4).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt
import soundfile

from be_my_ears.models import HTDEMUCS, HTDEMUCS_6S, Weights, fetch_weights, require

# Sobreposição entre os segmentos de inferência (o padrão do Demucs).
OVERLAP = 0.25


@dataclass(frozen=True)
class DemucsModel:
    name: str
    weights: Weights
    sources: tuple[str, ...]


DEMUCS_MODELS = {
    "htdemucs": DemucsModel("htdemucs", HTDEMUCS, ("drums", "bass", "other", "vocals")),
    "htdemucs_6s": DemucsModel(
        "htdemucs_6s", HTDEMUCS_6S, ("drums", "bass", "other", "vocals", "guitar", "piano")
    ),
}


class DemucsSeparator:
    """Separa com um modelo do Demucs e grava só o stem pedido."""

    def __init__(self, model: str, stem: str, models_dir: Path) -> None:
        spec = DEMUCS_MODELS[model]
        if stem not in spec.sources:
            raise ValueError(f"{model} não tem o stem {stem!r}; tem {list(spec.sources)}")
        self._spec = spec
        self._stem = stem
        self._torch = require("torch")
        apply = require("demucs.apply")
        states = require("demucs.states")
        self._audio = require("demucs.audio")
        self._apply_model = apply.apply_model
        path = fetch_weights(spec.weights, models_dir)
        # O pacote do Demucs é um pickle; só é carregado depois de conferido o SHA-256.
        self._model = apply.BagOfModels([states.load_model(path)])
        self._model.eval()
        sources = tuple(str(s) for s in self._model.sources)
        if sources != spec.sources:
            raise ValueError(f"{model}: stems {sources}, esperado {spec.sources}")
        self._samplerate = int(self._model.samplerate)
        self._channels = int(self._model.audio_channels)

    @property
    def name(self) -> str:
        return f"{self._spec.name}-{self._stem}"

    def separate(self, audio_path: Path, out_path: Path) -> Path:
        data, rate = soundfile.read(audio_path, dtype="float32", always_2d=True)
        stem = self._separate(np.ascontiguousarray(data.T), int(rate))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        # Float: o stem pode passar de 1,0 e não deve ser cortado.
        soundfile.write(out_path, stem.T, self._samplerate, subtype="FLOAT")
        return out_path

    def _separate(self, wav: npt.NDArray[np.float32], rate: int) -> npt.NDArray[np.float32]:
        """`wav` em (canais, amostras) → stem em (canais, amostras), na taxa do modelo."""
        torch = self._torch
        with torch.inference_mode():
            mix = self._audio.convert_audio(
                torch.from_numpy(wav), rate, self._samplerate, self._channels
            )
            # Mesma normalização do `demucs.api.Separator`.
            ref = mix.mean(0)
            mean = ref.mean()
            std = ref.std() + 1e-8
            out = self._apply_model(
                self._model,
                ((mix - mean) / std)[None],
                shifts=0,
                split=True,
                overlap=OVERLAP,
                progress=False,
                device="cpu",
            )
            out = out * std + mean
            index = self._spec.sources.index(self._stem)
            stem: npt.NDArray[np.float32] = out[0, index].numpy().astype(np.float32)
        return stem
