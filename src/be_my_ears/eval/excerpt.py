"""Corte dos trechos: do MIDI completo para os MIDIs do teclado e da banda, mais o gabarito.

Regras do corte (as mesmas para o gabarito e para o áudio):

- Entram só as notas com onset em `[start, start + duração - END_GUARD)`. Notas que começam
  antes do trecho ficam de fora do áudio e do gabarito, para não soarem sem onset no gabarito.
  O `END_GUARD` evita notas que começariam a soar no último instante do áudio.
- O offset de uma nota que atravessa o fim do trecho é cortado no fim do trecho.
- O estado do canal no início do trecho é preservado: controladores (volume, pedal etc.), valor
  de cada (N)RPN com a seleção atual, pitch bend e o efeito de um "reset all controllers"
  anterior. Eventos cuja ordem importa vão em ticks sucessivos (~0,5 ms), na ordem original.
- Notas iguais sobrepostas (mesmo pitch) são cortadas no onset da seguinte, como o MIDI exige.
- O teclado é renderizado sem pitch bend e só com os controladores de `KEYBOARD_CONTROLLERS`
  (volume, expressão, pan, pedais, reverb e chorus), para o áudio bater com o gabarito:
  nada de (N)RPN, portamento, modo mono ou modulação, que mudam a altura ou juntam notas.
- Todo MIDI do trecho termina com um evento neutro (texto) em `duração`: o FluidSynth para no
  último evento, e sem ele a cauda (release, reverb) seria cortada antes do fim do trecho.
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

# Seleção de (N)RPN, data entry e incremento/decremento: a ordem entre eles importa.
DATA_ENTRY_MSB = 6
DATA_ENTRY_LSB = 38
DATA_ENTRY = frozenset({6, 38, 96, 97})
RPN_SELECT = {101: ("rpn", 0), 100: ("rpn", 1), 99: ("nrpn", 0), 98: ("nrpn", 1)}
PARAMETER_CONTROLLERS = frozenset({6, 38, 96, 97, 98, 99, 100, 101})
RESET_ALL_CONTROLLERS = 121
# O que o "reset all controllers" zera (GM RP-015). Volume, pan e efeitos ficam; os valores
# dos (N)RPNs também, só a seleção volta a nula. O pitch bend volta ao centro.
RESET_BY_121 = frozenset({1, 11, 64, 65, 66, 67})
# Controladores que vão em ticks sucessivos: o pretty_midi reordena eventos do mesmo tick pelo
# número do controlador, o que poria o data entry antes da seleção ou o reset depois do resto.
ORDERED_CONTROLLERS = PARAMETER_CONTROLLERS | {RESET_ALL_CONTROLLERS}
NULL = 127
# Controladores que o teclado mantém (com `exact_pitch`): volume, pan, expressão, pedais (sustain,
# sostenuto, soft), reverb, chorus e o "reset all controllers". Os outros ficam de fora: (N)RPN
# (afinação, faixa de bend), portamento (5, 65, 84), modo mono/poly (126, 127), modulação (1),
# "all notes off" e afins, que mudam a altura ou o número de notas que soam. A seleção de banco
# (0, 32) também fica de fora: o pretty_midi grava o program change antes dela no mesmo tick,
# então ela não teria efeito; o timbre vem só do programa.
KEYBOARD_CONTROLLERS = frozenset({7, 10, 11, 64, 66, 67, 91, 93, RESET_ALL_CONTROLLERS})
# Evento neutro no fim de cada MIDI do trecho (ver a docstring do módulo).
END_MARKER = "bme-end"


Param = tuple[str, int, int]  # ("rpn" | "nrpn", MSB, LSB)


def _select(param: Param) -> list[tuple[int, int]]:
    kind, msb, lsb = param
    return [(101, msb), (100, lsb)] if kind == "rpn" else [(99, msb), (98, lsb)]


def _add_data_event(
    events: list[tuple[int, int]], number: int, value: int, channel_lsb: int | None
) -> None:
    """Acrescenta um data entry (6, 38) ou incremento (96, 97) ao histórico de um (N)RPN.

    O histórico é tocado na ordem original no início do trecho. Um data entry MSB (6) é uma
    escrita absoluta: zera o histórico, que recomeça com o LSB (38) atual do canal
    (`channel_lsb`, que pode ter sido escrito com outro parâmetro selecionado; o FluidSynth
    combina o MSB com ele) e o MSB. LSBs seguidos viram um só. Depois do último MSB, LSBs e
    incrementos intercalados se acumulam, porque cada um pode contar.
    """
    if number == DATA_ENTRY_MSB:
        events[:] = [] if channel_lsb is None else [(DATA_ENTRY_LSB, channel_lsb)]
    elif number == DATA_ENTRY_LSB and events and events[-1][0] == DATA_ENTRY_LSB:
        events.pop()
    events.append((number, value))


def _controllers(
    source: pretty_midi.Instrument, start: float, end: float, *, exact_pitch: bool
) -> tuple[list[pretty_midi.ControlChange], float | None]:
    """Controladores do trecho e o tempo do último reset (CC 121) antes dele.

    Antes do trecho, simula o estado do canal: valor de cada controlador comum, histórico de
    data entry de cada (N)RPN e a seleção atual. Esse estado vira eventos no início do trecho.
    Com `exact_pitch`, só passam os controladores de `KEYBOARD_CONTROLLERS`.
    """
    plain: dict[int, int] = {}
    params: dict[Param, list[tuple[int, int]]] = {}
    selection = {"rpn": [NULL, NULL], "nrpn": [NULL, NULL]}
    active: str | None = None
    last_reset: float | None = None
    channel_lsb: int | None = None  # CC 38 é do canal, não de um parâmetro
    inside: list[tuple[float, int, int]] = []

    for cc in sorted(source.control_changes, key=lambda c: c.time):
        if exact_pitch and cc.number not in KEYBOARD_CONTROLLERS:
            continue
        if cc.time > start:
            if cc.time < end:
                inside.append((cc.time - start, cc.number, cc.value))
            continue
        if cc.number == RESET_ALL_CONTROLLERS:
            for number in RESET_BY_121:
                plain.pop(number, None)
            selection = {"rpn": [NULL, NULL], "nrpn": [NULL, NULL]}
            active = None
            last_reset = cc.time
        elif cc.number in RPN_SELECT:
            kind, half = RPN_SELECT[cc.number]
            selection[kind][half] = cc.value
            active = kind
        elif cc.number in DATA_ENTRY:
            lsb_before = channel_lsb
            if cc.number == DATA_ENTRY_LSB:
                channel_lsb = cc.value
            if active is None or selection[active] == [NULL, NULL]:
                continue  # sem parâmetro selecionado, o data entry não tem efeito
            param: Param = (active, selection[active][0], selection[active][1])
            history = params.pop(param, [])
            _add_data_event(history, cc.number, cc.value, lsb_before)
            params[param] = history  # reinsere: ordem da última escrita
        elif cc.number not in PARAMETER_CONTROLLERS:
            plain.pop(cc.number, None)
            plain[cc.number] = cc.value

    events = [pretty_midi.ControlChange(n, v, 0.0) for n, v in plain.items()]
    ordered: list[tuple[int, int]] = []
    for param, history in params.items():
        ordered += _select(param)
        ordered += history
    if params or active is not None:
        current: Param = (
            (active, selection[active][0], selection[active][1])
            if active is not None
            else ("rpn", NULL, NULL)
        )
        ordered += _select(current)
    events += [
        pretty_midi.ControlChange(n, v, i * TICK_SECONDS) for i, (n, v) in enumerate(ordered)
    ]

    # Dentro do trecho: um grupo de eventos no mesmo instante que tenha um controlador sensível
    # vai inteiro em ticks sucessivos, na ordem original, sempre depois dos restaurados.
    sensitive_times = {t for t, n, _ in inside if n in ORDERED_CONTROLLERS}
    next_free = len(ordered) * TICK_SECONDS
    for time, number, value in inside:
        if time in sensitive_times or time < next_free:
            time = max(time, next_free)
            next_free = time + TICK_SECONDS
        events.append(pretty_midi.ControlChange(number, value, time))
    return events, last_reset


def cut_notes(
    notes: Sequence[pretty_midi.Note], start: float, duration: float
) -> list[pretty_midi.Note]:
    """Notas da janela `[start, start + duration)`, com tempo zerado, pelas regras do corte."""
    end = start + duration
    last_onset = end - END_GUARD
    window = sorted(
        (n for n in notes if start <= n.start < last_onset),
        key=lambda n: (n.pitch, n.start, -n.end),
    )
    out: list[pretty_midi.Note] = []
    for i, note in enumerate(window):
        offset = min(note.end, end)
        following = window[i + 1] if i + 1 < len(window) else None
        if following is not None and following.pitch == note.pitch:
            # MIDI não representa notas iguais sobrepostas num canal: corta na próxima.
            offset = min(offset, following.start)
        if offset - note.start < MIN_NOTE_SECONDS:
            continue
        out.append(
            pretty_midi.Note(
                velocity=note.velocity,
                pitch=note.pitch,
                start=note.start - start,
                end=offset - start,
            )
        )
    out.sort(key=lambda n: (n.start, n.pitch))
    return out


def cut_instrument(
    source: pretty_midi.Instrument,
    start: float,
    duration: float,
    *,
    program: int | None = None,
    name: str | None = None,
    exact_pitch: bool = False,
) -> pretty_midi.Instrument:
    """Copia uma faixa recortada na janela `[start, start + duration)`, com tempo zerado.

    Com `exact_pitch=True`, descarta o pitch bend e os controladores fora de
    `KEYBOARD_CONTROLLERS`: o áudio fica na altura exata das notas, uma por nota do gabarito.
    """
    end = start + duration
    out = pretty_midi.Instrument(
        program=source.program if program is None else program,
        is_drum=source.is_drum,
        name=source.name if name is None else name,
    )
    out.notes = cut_notes(source.notes, start, duration)

    out.control_changes, last_reset = _controllers(source, start, end, exact_pitch=exact_pitch)

    if exact_pitch:
        return out
    last_bend: pretty_midi.PitchBend | None = None
    for bend in sorted(source.pitch_bends, key=lambda b: b.time):
        if bend.time <= start:
            last_bend = bend
        elif bend.time < end:
            out.pitch_bends.append(pretty_midi.PitchBend(bend.pitch, bend.time - start))
    if last_bend is not None and (last_reset is None or last_bend.time > last_reset):
        out.pitch_bends.insert(0, pretty_midi.PitchBend(last_bend.pitch, 0.0))
    return out


def _excerpt_midi(duration: float) -> pretty_midi.PrettyMIDI:
    """MIDI vazio do trecho, com o evento neutro em `duration` (ver a docstring do módulo)."""
    midi = pretty_midi.PrettyMIDI(resolution=MIDI_RESOLUTION)
    midi.text_events.append(pretty_midi.Text(END_MARKER, duration))
    return midi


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

    keys = _excerpt_midi(duration)
    # Teclado na altura exata: o gabarito tem só o pitch da nota, e o áudio precisa bater com ele.
    keys.instruments.append(
        cut_instrument(tracks[keyboard_track], start, duration, exact_pitch=True)
    )

    band = _excerpt_midi(duration)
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
