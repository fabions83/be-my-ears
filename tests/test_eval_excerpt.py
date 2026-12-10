from pathlib import Path

import pretty_midi
import pytest
from eval_helpers import BASS, DRUMS, GUITAR, KEYS, VOICE, synthetic_song

from be_my_ears.eval.excerpt import (
    END_GUARD,
    END_MARKER,
    build_excerpt_midis,
    notes_of,
    write_and_reload,
)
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


def cut_band_track(song: pretty_midi.PrettyMIDI, track: int = BASS) -> pretty_midi.Instrument:
    _, band = build_excerpt_midis(
        song,
        keyboard_track=KEYS,
        voice_track=VOICE,
        band_tracks=(DRUMS, BASS, GUITAR),
        start=START,
        duration=DURATION,
    )
    return band.instruments[(DRUMS, BASS, GUITAR).index(track)]


def ccs_after_write(track: pretty_midi.Instrument, tmp_path: Path) -> list[tuple[int, int]]:
    midi = pretty_midi.PrettyMIDI(resolution=960)
    midi.instruments.append(track)
    reloaded = write_and_reload(midi, tmp_path / "t.mid")
    events = sorted(reloaded.instruments[0].control_changes, key=lambda c: c.time)
    return [(c.number, c.value) for c in events]


def test_rpn_state_is_replayed_in_order_and_nulled(tmp_path: Path) -> None:
    song = synthetic_song(1)
    song.instruments[BASS].control_changes = [
        pretty_midi.ControlChange(7, 90, 0.05),
        pretty_midi.ControlChange(101, 0, 0.1),
        pretty_midi.ControlChange(100, 0, 0.1),
        pretty_midi.ControlChange(6, 12, 0.1),
        pretty_midi.ControlChange(38, 0, 0.1),
        pretty_midi.ControlChange(101, 127, 0.2),
        pretty_midi.ControlChange(100, 127, 0.2),
    ]
    ccs = ccs_after_write(cut_band_track(song), tmp_path)
    assert (7, 90) in ccs
    rpn = [c for c in ccs if c[0] != 7]
    assert rpn == [(101, 0), (100, 0), (6, 12), (38, 0), (101, 127), (100, 127)]


def test_rpn_sequence_inside_window_keeps_order(tmp_path: Path) -> None:
    song = synthetic_song(1)
    t = START + 1.0
    song.instruments[BASS].control_changes = [
        pretty_midi.ControlChange(121, 0, t),
        pretty_midi.ControlChange(64, 127, t),
        pretty_midi.ControlChange(101, 0, t),
        pretty_midi.ControlChange(100, 0, t),
        pretty_midi.ControlChange(6, 7, t),
    ]
    ccs = ccs_after_write(cut_band_track(song), tmp_path)
    assert [c[0] for c in ccs] == [121, 64, 101, 100, 6]


def test_reset_all_controllers_before_window_is_applied() -> None:
    song = synthetic_song(1)
    song.instruments[BASS].control_changes = [
        pretty_midi.ControlChange(7, 90, 0.1),
        pretty_midi.ControlChange(64, 127, 0.2),
        pretty_midi.ControlChange(121, 0, 0.3),
        pretty_midi.ControlChange(11, 50, 0.4),
    ]
    song.instruments[BASS].pitch_bends = [pretty_midi.PitchBend(4096, 0.25)]
    track = cut_band_track(song)
    assert {(c.number, c.value) for c in track.control_changes} == {(7, 90), (11, 50)}
    assert track.pitch_bends == []  # o reset recentraliza o bend


def test_keyboard_drops_rpn_tuning() -> None:
    song = synthetic_song(1)
    song.instruments[KEYS].control_changes = [
        pretty_midi.ControlChange(101, 0, 0.1),
        pretty_midi.ControlChange(100, 2, 0.1),
        pretty_midi.ControlChange(6, 65, 0.1),  # coarse tune +1 semitom
        pretty_midi.ControlChange(7, 100, 0.1),
    ]
    ccs = {(c.number, c.value) for c in cut_keys(song).instruments[0].control_changes}
    assert ccs == {(7, 100)}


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


def test_keyboard_keeps_only_allowed_controllers() -> None:
    song = synthetic_song(1)
    song.instruments[KEYS].control_changes = [
        pretty_midi.ControlChange(number, 64, 0.1)
        for number in (0, 1, 5, 7, 10, 11, 32, 64, 65, 66, 67, 84, 91, 93, 123, 126, 127)
    ]
    song.instruments[KEYS].control_changes += [
        pretty_midi.ControlChange(65, 127, START + 0.5),  # portamento ligado dentro do trecho
        pretty_midi.ControlChange(126, 1, START + 0.5),  # modo mono dentro do trecho
        pretty_midi.ControlChange(11, 90, START + 0.5),
    ]
    ccs = {c.number for c in cut_keys(song).instruments[0].control_changes}
    assert ccs == {7, 10, 11, 64, 66, 67, 91, 93}


def test_band_keeps_portamento_and_modulation() -> None:
    song = synthetic_song(1)
    song.instruments[BASS].control_changes = [
        pretty_midi.ControlChange(65, 127, 0.1),
        pretty_midi.ControlChange(1, 30, START + 0.5),
    ]
    ccs = {(c.number, c.value) for c in cut_band_track(song).control_changes}
    assert ccs == {(65, 127), (1, 30)}


def test_data_increment_before_window_is_replayed(tmp_path: Path) -> None:
    song = synthetic_song(1)
    song.instruments[BASS].control_changes = [
        pretty_midi.ControlChange(101, 0, 0.1),
        pretty_midi.ControlChange(100, 0, 0.1),
        pretty_midi.ControlChange(6, 2, 0.1),
        pretty_midi.ControlChange(96, 0, 0.2),  # faixa de bend: 2 → 3
        pretty_midi.ControlChange(96, 0, 0.3),  # → 4
        pretty_midi.ControlChange(97, 0, 0.4),  # → 3
    ]
    ccs = ccs_after_write(cut_band_track(song), tmp_path)
    assert ccs == [(101, 0), (100, 0), (6, 2), (96, 0), (96, 0), (97, 0), (101, 0), (100, 0)]


def test_new_data_entry_msb_drops_older_history(tmp_path: Path) -> None:
    song = synthetic_song(1)
    song.instruments[BASS].control_changes = [
        pretty_midi.ControlChange(101, 0, 0.1),
        pretty_midi.ControlChange(100, 0, 0.1),
        pretty_midi.ControlChange(6, 2, 0.1),
        pretty_midi.ControlChange(38, 10, 0.2),
        pretty_midi.ControlChange(96, 0, 0.3),
        pretty_midi.ControlChange(38, 20, 0.4),
        pretty_midi.ControlChange(38, 30, 0.5),
        pretty_midi.ControlChange(6, 12, 0.6),
    ]
    ccs = ccs_after_write(cut_band_track(song), tmp_path)
    # O MSB novo anula o histórico anterior; o LSB do canal vem antes dele.
    assert ccs == [(101, 0), (100, 0), (38, 30), (6, 12), (101, 0), (100, 0)]


def test_data_history_stays_short_with_many_writes(tmp_path: Path) -> None:
    song = synthetic_song(1)
    ccs = [pretty_midi.ControlChange(101, 0, 0.05), pretty_midi.ControlChange(100, 0, 0.05)]
    for i in range(500):
        t = 0.1 + i * 0.003
        ccs += [
            pretty_midi.ControlChange(96, 0, t),
            pretty_midi.ControlChange(38, i % 100, t + 0.001),
            pretty_midi.ControlChange(6, 2, t + 0.002),
        ]
    song.instruments[BASS].control_changes = ccs
    replayed = ccs_after_write(cut_band_track(song), tmp_path)
    assert replayed == [(101, 0), (100, 0), (38, 99), (6, 2), (101, 0), (100, 0)]


def test_every_excerpt_midi_ends_at_the_window_end(tmp_path: Path) -> None:
    song = synthetic_song(1)
    # O teclado para cedo: sem o evento final, o MIDI acabaria em ~1 s.
    song.instruments[KEYS].notes = [pretty_midi.Note(100, 60, START, START + 0.5)]
    keys, band = build_excerpt_midis(
        song,
        keyboard_track=KEYS,
        voice_track=VOICE,
        band_tracks=(DRUMS, BASS, GUITAR),
        start=START,
        duration=DURATION,
    )
    for name, midi in (("keys", keys), ("band", band)):
        reloaded = write_and_reload(midi, tmp_path / f"{name}.mid")
        assert reloaded.get_end_time() == pytest.approx(DURATION, abs=0.001)
        assert [t.text for t in reloaded.text_events] == [END_MARKER]
    assert len(notes_of(keys)) == 1


def test_msb_uses_the_channel_lsb_written_for_another_parameter(tmp_path: Path) -> None:
    song = synthetic_song(1)
    song.instruments[BASS].control_changes = [
        pretty_midi.ControlChange(99, 1, 0.1),  # NRPN A
        pretty_midi.ControlChange(98, 1, 0.1),
        pretty_midi.ControlChange(38, 10, 0.2),
        pretty_midi.ControlChange(99, 2, 0.3),  # NRPN B
        pretty_midi.ControlChange(98, 2, 0.3),
        pretty_midi.ControlChange(38, 20, 0.4),
        pretty_midi.ControlChange(99, 1, 0.5),  # A de novo: o MSB usa o LSB 20 do canal
        pretty_midi.ControlChange(98, 1, 0.5),
        pretty_midi.ControlChange(6, 3, 0.6),
    ]
    ccs = ccs_after_write(cut_band_track(song), tmp_path)
    assert ccs == [(99, 2), (98, 2), (38, 20), (99, 1), (98, 1), (38, 20), (6, 3), (99, 1), (98, 1)]
