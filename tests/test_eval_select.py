import pretty_midi
from eval_helpers import BASS, DRUMS, GUITAR, KEYS, VOICE, synthetic_song

from be_my_ears.eval.gm import Timbre
from be_my_ears.eval.select import candidates_in

SHA = "0" * 64


def test_finds_keyboard_with_band_and_voice() -> None:
    midi = synthetic_song(3, keyboard_program=18, seconds=40.0)
    [c] = candidates_in(midi, source="a/b.mid", sha256=SHA, duration=30.0)
    assert c.timbre == Timbre.ORGAN
    assert (c.keyboard_track, c.voice_track) == (KEYS, VOICE)
    assert c.band_tracks == (DRUMS, BASS, GUITAR)
    assert c.start in (0.0, 5.0, 10.0)


def test_requires_every_band_part() -> None:
    midi = synthetic_song(3, seconds=40.0)
    midi.instruments[GUITAR].notes.clear()
    assert candidates_in(midi, source="a/b.mid", sha256=SHA, duration=30.0) == []


def test_rejects_keyboard_doubling_the_voice() -> None:
    midi = synthetic_song(3, seconds=40.0)
    keys = midi.instruments[KEYS]
    keys.notes = [
        pretty_midi.Note(80, n.pitch - 12, n.start, n.end) for n in midi.instruments[VOICE].notes
    ] * 2
    assert candidates_in(midi, source="a/b.mid", sha256=SHA, duration=30.0) == []


def test_rejects_muted_keyboard() -> None:
    midi = synthetic_song(3, seconds=40.0)
    midi.instruments[KEYS].control_changes.append(pretty_midi.ControlChange(7, 0, 0.0))
    midi.instruments[KEYS].control_changes.sort(key=lambda c: c.time)
    assert candidates_in(midi, source="a/b.mid", sha256=SHA, duration=30.0) == []
