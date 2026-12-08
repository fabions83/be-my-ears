import numpy as np
import pytest

from be_my_ears.eval import render


def tone(seconds: float, amplitude: float, freq: float = 440.0) -> render.Audio:
    t = np.arange(int(seconds * render.SAMPLE_RATE)) / render.SAMPLE_RATE
    mono = (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    return np.stack([mono, mono], axis=1)


def test_fit_length_cuts_and_pads() -> None:
    audio = tone(1.0, 0.5)
    assert render.fit_length(audio, 100).shape == (100, 2)
    padded = render.fit_length(audio, audio.shape[0] + 10)
    assert padded.shape == (audio.shape[0] + 10, 2)
    assert not padded[-10:].any()


def test_scenario_a_level() -> None:
    a = render.scenario_a(tone(1.0, 0.001))
    assert render.rms_dbfs(a) == pytest.approx(render.KEYS_RMS_DBFS, abs=0.01)


def test_scenario_b_band_is_6db_above_keys() -> None:
    keys, band = tone(1.0, 0.3, 440.0), tone(1.0, 0.01, 97.0)
    mix = render.scenario_b(keys, band)
    band_only = mix - render.set_level(keys, render.KEYS_RMS_DBFS)
    assert render.rms_dbfs(band_only) == pytest.approx(
        render.KEYS_RMS_DBFS + render.BAND_TO_KEYS_DB, abs=0.05
    )
    assert np.max(np.abs(mix)) <= render.PEAK_LIMIT


def test_silent_stem_is_an_error() -> None:
    with pytest.raises(render.RenderError):
        render.scenario_a(np.zeros((100, 2), dtype=np.float32))
