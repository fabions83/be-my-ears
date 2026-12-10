"""Smoke test do eval: MIDIs sintéticos → FluidSynth → cenários A e B → oráculo com F1 = 1,0.

Precisa do `fluidsynth` e de um soundfont GM. Procura o soundfont em `BME_EVAL_SOUNDFONT` ou no
cache do `bme-eval fetch`. Sem eles o teste é pulado, a menos que `BME_EVAL_SMOKE_REQUIRED=1`
(o CI define), quando a falta vira erro.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

import numpy as np
import pretty_midi
import pytest
import soundfile
from eval_helpers import BASS, DRUMS, GUITAR, KEYS, VOICE, synthetic_song

from be_my_ears.eval.dataset import RenderedExcerpt, Scenario, build_excerpt
from be_my_ears.eval.excerpt import build_excerpt_midis, write_and_reload
from be_my_ears.eval.gm import Timbre
from be_my_ears.eval.manifest import ExcerptSpec
from be_my_ears.eval.oracle import OracleTranscriber
from be_my_ears.eval.render import SAMPLE_RATE, render_full
from be_my_ears.eval.runner import evaluate

DURATION = 4.0
ROOT = Path(__file__).resolve().parent.parent


def find_soundfont() -> Path | None:
    env = os.environ.get("BME_EVAL_SOUNDFONT")
    if env:
        return Path(env)
    cached = sorted((ROOT / "data" / "cache" / "eval" / "soundfont").glob("*.sf2"))
    return cached[0] if cached else None


@pytest.fixture(scope="module")
def soundfont() -> Path:
    found = find_soundfont()
    missing = shutil.which("fluidsynth") is None or found is None or not found.is_file()
    if missing:
        message = "smoke do eval precisa do fluidsynth e de um soundfont (BME_EVAL_SOUNDFONT)"
        if os.environ.get("BME_EVAL_SMOKE_REQUIRED") == "1":
            pytest.fail(message)
        pytest.skip(message)
    assert found is not None
    return found


def spec(excerpt_id: str, timbre: Timbre) -> ExcerptSpec:
    return ExcerptSpec(
        id=excerpt_id,
        timbre=timbre,
        source="sintetico",
        sha256="0" * 64,
        keyboard_track=KEYS,
        voice_track=VOICE,
        band_tracks=(DRUMS, BASS, GUITAR),
        start=2.0,
        keyboard_notes=0,
    )


def build(soundfont: Path, out: Path) -> list[RenderedExcerpt]:
    cases = [("piano-01", Timbre.PIANO, 0, 1), ("organ-01", Timbre.ORGAN, 18, 2)]
    return [
        build_excerpt(
            synthetic_song(seed, keyboard_program=program),
            spec(excerpt_id, timbre),
            duration=DURATION,
            soundfont=soundfont,
            out_dir=out / excerpt_id,
        )
        for excerpt_id, timbre, program, seed in cases
    ]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_oracle_scores_one_in_both_scenarios(soundfont: Path, tmp_path: Path) -> None:
    excerpts = build(soundfont, tmp_path)
    oracle = OracleTranscriber({p: e.reference for e in excerpts for p in e.audio.values()})
    report = evaluate(oracle, excerpts)
    for scenario in Scenario:
        assert report.summary(scenario).f1 == 1.0
        for timbre in (Timbre.PIANO, Timbre.ORGAN):
            assert report.summary(scenario, timbre).f1 == 1.0
    assert "| A — teclado isolado | todos | 2 |" in report.to_markdown()

    for excerpt in excerpts:
        a, rate = soundfile.read(excerpt.audio[Scenario.A], dtype="float32", always_2d=True)
        b, _ = soundfile.read(excerpt.audio[Scenario.B], dtype="float32", always_2d=True)
        assert rate == SAMPLE_RATE
        assert a.shape == b.shape == (int(DURATION * SAMPLE_RATE), 2)
        assert np.max(np.abs(a)) > 0.01
        assert not np.allclose(a, b)  # o cenário B tem a banda


def test_render_covers_the_whole_window_when_keys_stop_early(
    soundfont: Path, tmp_path: Path
) -> None:
    song = synthetic_song(1)
    # O teclado para em 0,2 s de um trecho de 6 s. Sem o evento final, o FluidSynth pararia
    # ~3 s depois da última nota, e o resto do trecho viraria silêncio de preenchimento.
    song.instruments[KEYS].notes = [pretty_midi.Note(110, 60, 1.0, 1.2)]
    keys, _ = build_excerpt_midis(
        song,
        keyboard_track=KEYS,
        voice_track=VOICE,
        band_tracks=(DRUMS, BASS, GUITAR),
        start=1.0,
        duration=6.0,
    )
    write_and_reload(keys, tmp_path / "keys.mid")
    audio = render_full(tmp_path / "keys.mid", soundfont)
    assert audio.shape[0] >= 6.0 * SAMPLE_RATE


def test_rendering_is_deterministic(soundfont: Path, tmp_path: Path) -> None:
    first = build(soundfont, tmp_path / "1")
    second = build(soundfont, tmp_path / "2")
    for x, y in zip(first, second, strict=True):
        assert x.reference == y.reference
        for scenario in Scenario:
            assert digest(x.audio[scenario]) == digest(y.audio[scenario])
