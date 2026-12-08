"""Corte dos trechos: do MIDI completo para os MIDIs do teclado e da banda, mais o gabarito.

Regras do corte (as mesmas para o gabarito e para o áudio):

- Entram só as notas com onset em `[start, start + duração - END_GUARD)`. Notas que começam
  antes do trecho ficam de fora do áudio e do gabarito, para não soarem sem onset no gabarito.
  O `END_GUARD` evita notas que começariam a soar no último instante do áudio.
- O offset de uma nota que atravessa o fim do trecho é cortado no fim do trecho.
- O estado dos controladores (volume, pedal etc.) e do pitch bend no início do trecho é
  preservado: o último valor anterior ao trecho vai para o tempo 0. Seleção de RPN e data entry
  vão em ticks sucessivos, na ordem original; um "reset all controllers" anterior é aplicado.
- Notas iguais sobrepostas (mesmo pitch) são cortadas no onset da seguinte, como o MIDI exige.
- O teclado é renderizado sem pitch bend, para o áudio bater com o pitch do gabarito.
- O gabarito é lido do MIDI do teclado já gravado, para casar ao tick com o que foi renderizado.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pretty_midi

from be_my_ears.eval.gm import VOICE_SUBSTITUTE_PROGRAM
from be_my_ears.notes import Note, sorted_notes

END_GUARD = 0.1  # segundos
MIN_NOTE_SECONDS = 0.01
MIDI_RESOLUTION = 960  # ticks por semínima a 120 bpm: ~0,5 ms por tick
TICK_SECONDS = 60.0 / (120.0 * MIDI_RESOLUTION)  # o PrettyMIDI grava a 120 bpm

# Controladores cuja ordem importa: seleção de (N)RPN e data entry. O pretty_midi reordena eventos
# do mesmo tick pelo número do controlador, então esses vão em ticks sucessivos.
ORDERED_CONTROLLERS = frozenset({6, 38, 98, 99, 100, 101})
RESET_ALL_CONTROLLERS = 121
# O que o "reset all controllers" zera (GM RP-015). Volume, pan e efeitos ficam.
RESET_BY_121 = frozenset({1, 11, 64, 65, 66, 67, 98, 99, 100, 101})


def cut_instrument(
    source: pretty_midi.Instrument,
    start: float,
    duration: float,
    *,
    program: int | None = None,
    name: str | None = None,
    pitch_bends: bool = True,
) -> pretty_midi.Instrument:
    """Copia uma faixa recortada na janela `[start, start + duration)`, com tempo zerado.

    Com `pitch_bends=False`, descarta o pitch bend: o áudio fica na altura exata das notas.
    """
    end = start + duration
    last_onset = end - END_GUARD
    out = pretty_midi.Instrument(
        program=source.program if program is None else program,
        is_drum=source.is_drum,
        name=source.name if name is None else name,
    )
    window = sorted(
        (n for n in source.notes if start <= n.start < last_onset),
        key=lambda n: (n.pitch, n.start, -n.end),
    )
    for i, note in enumerate(window):
        offset = min(note.end, end)
        following = window[i + 1] if i + 1 < len(window) else None
        if following is not None and following.pitch == note.pitch:
            # MIDI não representa notas iguais sobrepostas num canal: corta na próxima.
            offset = min(offset, following.start)
        if offset - note.start < MIN_NOTE_SECONDS:
            continue
        out.notes.append(
            pretty_midi.Note(
                velocity=note.velocity,
                pitch=note.pitch,
                start=note.start - start,
                end=offset - start,
            )
        )
    out.notes.sort(key=lambda n: (n.start, n.pitch))

    last_cc: dict[int, pretty_midi.ControlChange] = {}
    for cc in sorted(source.control_changes, key=lambda c: c.time):
        if cc.time <= start:
            if cc.number == RESET_ALL_CONTROLLERS:
                for number in RESET_BY_121:
                    last_cc.pop(number, None)
                continue
            last_cc.pop(cc.number, None)  # mantém a ordem da última ocorrência
            last_cc[cc.number] = cc
        elif cc.time < end:
            out.control_changes.append(
                pretty_midi.ControlChange(cc.number, cc.value, cc.time - start)
            )
    restored = [
        pretty_midi.ControlChange(c.number, c.value, 0.0)
        for c in last_cc.values()
        if c.number not in ORDERED_CONTROLLERS
    ]
    ordered = [c for c in last_cc.values() if c.number in ORDERED_CONTROLLERS]
    restored += [
        pretty_midi.ControlChange(c.number, c.value, i * TICK_SECONDS)
        for i, c in enumerate(ordered)
    ]
    out.control_changes[:0] = restored

    if not pitch_bends:
        return out
    last_bend: pretty_midi.PitchBend | None = None
    for bend in sorted(source.pitch_bends, key=lambda b: b.time):
        if bend.time <= start:
            last_bend = bend
        elif bend.time < end:
            out.pitch_bends.append(pretty_midi.PitchBend(bend.pitch, bend.time - start))
    if last_bend is not None:
        out.pitch_bends.insert(0, pretty_midi.PitchBend(last_bend.pitch, 0.0))
    return out


def build_excerpt_midis(
    midi: pretty_midi.PrettyMIDI,
    *,
    keyboard_track: int,
    voice_track: int,
    band_tracks: Sequence[int],
    start: float,
    duration: float,
) -> tuple[pretty_midi.PrettyMIDI, pretty_midi.PrettyMIDI]:
    """Monta os MIDIs do trecho: (teclado sozinho, banda sem o teclado).

    A banda leva as faixas de `band_tracks` (bateria, baixo, guitarra) e a voz substituta: a
    faixa `voice_track` tocada com o timbre "Voice Oohs".
    """
    tracks = midi.instruments
    used = [keyboard_track, voice_track, *band_tracks]
    if len(set(used)) != len(used):
        raise ValueError(f"faixas repetidas no trecho: {used}")
    for index in used:
        if not 0 <= index < len(tracks):
            raise ValueError(f"faixa {index} não existe (o MIDI tem {len(tracks)})")
    if tracks[keyboard_track].is_drum:
        raise ValueError("a faixa de teclado não pode ser de bateria")

    keys = pretty_midi.PrettyMIDI(resolution=MIDI_RESOLUTION)
    # Sem pitch bend no teclado: o gabarito tem só o pitch da nota, e o áudio precisa bater com ele.
    keys.instruments.append(
        cut_instrument(tracks[keyboard_track], start, duration, pitch_bends=False)
    )

    band = pretty_midi.PrettyMIDI(resolution=MIDI_RESOLUTION)
    for index in band_tracks:
        band.instruments.append(cut_instrument(tracks[index], start, duration))
    voice = cut_instrument(
        tracks[voice_track],
        start,
        duration,
        program=VOICE_SUBSTITUTE_PROGRAM,
        name="voz substituta",
    )
    voice.is_drum = False
    band.instruments.append(voice)
    return keys, band


def notes_of(midi: pretty_midi.PrettyMIDI) -> list[Note]:
    """Notas de todas as faixas não percussivas de um MIDI, na ordem canônica."""
    notes = [
        Note(onset=n.start, offset=n.end, pitch=n.pitch, velocity=n.velocity)
        for track in midi.instruments
        if not track.is_drum
        for n in track.notes
        if n.end > n.start
    ]
    return sorted_notes(notes)


def write_and_reload(midi: pretty_midi.PrettyMIDI, path: Path) -> pretty_midi.PrettyMIDI:
    midi.write(path)
    return pretty_midi.PrettyMIDI(path)
