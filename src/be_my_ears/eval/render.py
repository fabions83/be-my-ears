"""Renderização com o FluidSynth (linha de comando) e mixagem dos cenários A e B."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import numpy.typing as npt
import soundfile

SAMPLE_RATE = 44_100
# Nível do teclado sozinho (cenário A), em dBFS RMS.
KEYS_RMS_DBFS = -20.0
# No cenário B, a banda (bateria + baixo + guitarra + voz) soma 6 dB acima do teclado: o mesmo que
# quatro fontes descorrelacionadas, cada uma no nível do teclado (ver ADR-0002).
BAND_TO_KEYS_DB = 6.0
PEAK_LIMIT = 0.98

Audio = npt.NDArray[np.float32]


class RenderError(RuntimeError):
    pass


def fluidsynth_binary() -> str:
    path = shutil.which("fluidsynth")
    if path is None:
        raise RenderError(
            "fluidsynth não encontrado no PATH. Instale com `brew install fluid-synth` (macOS) "
            "ou `apt-get install fluidsynth` (Linux)."
        )
    return path


def fluidsynth_version() -> str:
    result = subprocess.run(
        [fluidsynth_binary(), "--version"], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RenderError(f"fluidsynth --version falhou: {result.stderr.strip()}")
    first = result.stdout.strip().splitlines()[0] if result.stdout.strip() else "desconhecida"
    return first.removeprefix("FluidSynth runtime version ").strip()


def render_midi(midi_path: Path, soundfont: Path, duration: float) -> Audio:
    """Renderiza um MIDI em estéreo float32, com exatamente `duration` segundos.

    O FluidSynth para pouco depois do último evento do MIDI: os MIDIs do trecho terminam com um
    evento neutro em `duration` (ver `excerpt`), para a cauda das notas não ser cortada nem
    trocada por silêncio.
    """
    return fit_length(render_full(midi_path, soundfont), round(duration * SAMPLE_RATE))


def render_full(midi_path: Path, soundfont: Path) -> Audio:
    """Renderiza um MIDI inteiro em estéreo float32, até onde o FluidSynth parar.

    Reverb e chorus ficam nos padrões do FluidSynth; um único núcleo de CPU mantém a saída
    determinística.
    """
    with tempfile.TemporaryDirectory(prefix="bme-render-") as tmp:
        wav = Path(tmp) / "out.wav"
        command = [
            fluidsynth_binary(),
            "-n",
            "-i",
            "-q",
            "-o",
            "synth.cpu-cores=1",
            "-r",
            str(SAMPLE_RATE),
            "-T",
            "wav",
            "-O",
            "float",
            "-F",
            str(wav),
            str(soundfont),
            str(midi_path),
        ]
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if result.returncode != 0 or not wav.exists():
            raise RenderError(f"fluidsynth falhou ({result.returncode}): {result.stderr.strip()}")
        audio, rate = soundfile.read(wav, dtype="float32", always_2d=True)
    if rate != SAMPLE_RATE:
        raise RenderError(f"taxa de amostragem inesperada: {rate}")
    return audio


def fit_length(audio: Audio, samples: int) -> Audio:
    """Corta ou completa com silêncio até `samples` amostras."""
    if audio.shape[0] >= samples:
        return np.ascontiguousarray(audio[:samples])
    pad = np.zeros((samples - audio.shape[0], audio.shape[1]), dtype=np.float32)
    return np.concatenate([audio, pad])


def rms_dbfs(audio: Audio) -> float:
    rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))
    return -np.inf if rms == 0.0 else 20.0 * float(np.log10(rms))


def set_level(audio: Audio, target_dbfs: float) -> Audio:
    current = rms_dbfs(audio)
    if not np.isfinite(current):
        raise RenderError("áudio silencioso: não dá para ajustar o nível")
    gain = 10.0 ** ((target_dbfs - current) / 20.0)
    return (audio * np.float32(gain)).astype(np.float32)


def limit_peak(audio: Audio) -> Audio:
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak <= PEAK_LIMIT:
        return audio
    return (audio * np.float32(PEAK_LIMIT / peak)).astype(np.float32)


def scenario_a(keys: Audio) -> Audio:
    """Cenário A: o teclado sozinho, no nível de referência."""
    return limit_peak(set_level(keys, KEYS_RMS_DBFS))


def scenario_b(keys: Audio, band: Audio) -> Audio:
    """Cenário B: o mesmo teclado mixado com a banda, `BAND_TO_KEYS_DB` acima dele."""
    if keys.shape != band.shape:
        raise RenderError(f"stems com formatos diferentes: {keys.shape} e {band.shape}")
    mix = set_level(keys, KEYS_RMS_DBFS) + set_level(band, KEYS_RMS_DBFS + BAND_TO_KEYS_DB)
    return limit_peak(mix.astype(np.float32))


def write_wav(path: Path, audio: Audio) -> None:
    """Grava em PCM 16 bits: lido por qualquer biblioteca de áudio e com bytes reprodutíveis.

    WAV em float não serve: o libsndfile grava nele um chunk PEAK com a hora da gravação.
    """
    soundfile.write(path, audio, SAMPLE_RATE, subtype="PCM_16")
