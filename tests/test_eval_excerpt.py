from pathlib import Path

import pretty_midi
import pytest
from eval_helpers import BASS, DRUMS, GUITAR, KEYS, VOICE, synthetic_song

from be_my_ears.eval.excerpt import END_GUARD, build_excerpt_midis, notes_of, write_and_reload
from be_my_ears.eval.gm import VOICE_SUBSTITUTE_PROGRAM

START, DURATION = 2.0, 4.0


def cut() -> tuple[pretty_midi.PrettyMIDI, pretty_midi.PrettyMIDI]:
    return build_excerpt_midis(
        synthetic_song(1),
        keyboard_track=KEYS,
        voice_track=VOICE,
        band_tracks=(DRUMS, BASS, GUITAR),
        start=START,
        duration=DURATION,
    )


def test_reference_has_only_onsets_inside_the_window() -> None:
    source = synthetic_song(1).instruments[KEYS].notes
    keys, _ = cut()
    notes = notes_of(keys)
    expected = [n for n in source if START <= n.start < START + DURATION - END_GUARD]
    assert len(notes) == len(expected)
    assert all(0.0 <= n.onset < DURATION - END_GUARD for n in notes)
    assert all(n.offset <= DURATION for n in notes)
    # A nota que começa em 1,5 s (antes do trecho) não entra; a que atravessa o fim é cortada.
    assert 84 not in {n.pitch for n in notes if n.onset < 0.7}
    long_note = [n for n in notes if n.pitch == 86 and n.onset == pytest.approx(3.7)]
    assert long_note and long_note[0].offset == pytest.approx(DURATION)


def test_band_has_voice_substitute_and_no_keyboard() -> None:
    _, band = cut()
    programs = [(t.program, t.is_drum) for t in band.instruments]
    assert programs == [(0, True), (33, False), (29, False), (VOICE_SUBSTITUTE_PROGRAM, False)]


def test_controller_state_is_carried_to_time_zero() -> None:
    keys, _ = cut()
    ccs = {(c.number, c.value, c.time) for c in keys.instruments[0].control_changes}
    # Volume 100 e pedal liberado em 1,9 s: os dois valem no início do trecho.
    assert (7, 100, 0.0) in ccs
    assert (64, 0, 0.0) in ccs


def test_keyboard_has_no_pitch_bend_but_band_keeps_it() -> None:
    song = synthetic_song(1)
    song.instruments[KEYS].pitch_bends.append(pretty_midi.PitchBend(4096, 1.0))
    song.instruments[VOICE].pitch_bends.append(pretty_midi.PitchBend(2048, 1.0))
    keys, band = build_excerpt_midis(
        song,
        keyboard_track=KEYS,
        voice_track=VOICE,
        band_tracks=(DRUMS, BASS, GUITAR),
        start=START,
        duration=DURATION,
    )
    assert keys.instruments[0].pitch_bends == []
    assert [(b.pitch, b.time) for b in band.instruments[-1].pitch_bends] == [(2048, 0.0)]


def cut_keys(song: pretty_midi.PrettyMIDI) -> pretty_midi.PrettyMIDI:
    keys, _ = build_excerpt_midis(
        song,
        keyboard_track=KEYS,
        voice_track=VOICE,
        band_tracks=(DRUMS, BASS, GUITAR),
        start=START,
        duration=DURATION,
    )
    return keys


def test_restored_controllers_keep_original_order_after_write(tmp_path: Path) -> None:
    song = synthetic_song(1)
    song.instruments[KEYS].control_changes = [
        pretty_midi.ControlChange(7, 90, 0.05),
        pretty_midi.ControlChange(101, 0, 0.1),
        pretty_midi.ControlChange(100, 0, 0.2),
        pretty_midi.ControlChange(6, 12, 0.3),
        pretty_midi.ControlChange(38, 0, 0.4),
    ]
    reloaded = write_and_reload(cut_keys(song), tmp_path / "keys.mid")
    ccs = sorted(reloaded.instruments[0].control_changes, key=lambda c: c.time)
    assert [c.number for c in ccs if c.number != 7] == [101, 100, 6, 38]
    assert all(c.time < 0.01 for c in ccs)


def test_reset_all_controllers_before_window_is_applied() -> None:
    song = synthetic_song(1)
    song.instruments[KEYS].control_changes = [
        pretty_midi.ControlChange(7, 90, 0.1),
        pretty_midi.ControlChange(64, 127, 0.2),
        pretty_midi.ControlChange(121, 0, 0.3),
        pretty_midi.ControlChange(11, 50, 0.4),
    ]
    ccs = {(c.number, c.value) for c in cut_keys(song).instruments[0].control_changes}
    assert ccs == {(7, 90), (11, 50)}


def test_overlapping_same_pitch_notes_match_after_write(tmp_path: Path) -> None:
    song = synthetic_song(1)
    track = song.instruments[KEYS]
    track.notes.append(pretty_midi.Note(90, 90, 2.5, 3.5))
    track.notes.append(pretty_midi.Note(90, 90, 3.0, 3.2))  # dentro da anterior
    track.notes.append(pretty_midi.Note(90, 90, 3.0, 3.1))  # duplicada no mesmo onset
    keys = cut_keys(song)
    before = notes_of(keys)
    after = notes_of(write_and_reload(keys, tmp_path / "keys.mid"))
    assert len(after) == len(before)
    assert [n.onset for n in before if n.pitch == 90] == pytest.approx([0.5, 1.0])


def test_reference_survives_midi_roundtrip(tmp_path: Path) -> None:
    keys, _ = cut()
    reloaded = notes_of(write_and_reload(keys, tmp_path / "keys.mid"))
    original = notes_of(keys)
    assert [n.pitch for n in reloaded] == [n.pitch for n in original]
    assert all(abs(a.onset - b.onset) < 0.001 for a, b in zip(reloaded, original, strict=True))


@pytest.mark.parametrize(
    ("keyboard", "voice", "band"),
    [(KEYS, KEYS, (DRUMS,)), (KEYS, VOICE, (99,)), (DRUMS, VOICE, (BASS,))],
)
def test_invalid_tracks(keyboard: int, voice: int, band: tuple[int, ...]) -> None:
    with pytest.raises(ValueError):
        build_excerpt_midis(
            synthetic_song(1),
            keyboard_track=keyboard,
            voice_track=voice,
            band_tracks=band,
            start=START,
            duration=DURATION,
        )
