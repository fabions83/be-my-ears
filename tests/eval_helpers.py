"""MIDIs sintéticos para os testes do eval: pequenos, gerados no teste, sem download."""

from __future__ import annotations

import random

import pretty_midi

KEYS, DRUMS, BASS, GUITAR, VOICE, STRINGS = range(6)


def synthetic_song(
    seed: int, keyboard_program: int = 0, seconds: float = 8.0
) -> pretty_midi.PrettyMIDI:
    """Uma "música" com teclado, bateria, baixo, guitarra, voz e cordas, nessa ordem de faixa.

    As cordas (que não entram em nenhum cenário) servem para testar que faixas fora do trecho
    são descartadas.
    """
    rng = random.Random(seed)
    midi = pretty_midi.PrettyMIDI(resolution=960)
    keys = pretty_midi.Instrument(program=keyboard_program, name="Keys")
    drums = pretty_midi.Instrument(program=0, is_drum=True, name="Drums")
    bass = pretty_midi.Instrument(program=33, name="Bass")
    guitar = pretty_midi.Instrument(program=29, name="Guitar")
    voice = pretty_midi.Instrument(program=0, name="Lead Vocal")
    strings = pretty_midi.Instrument(program=48, name="Strings")

    keys.control_changes.append(pretty_midi.ControlChange(7, 100, 0.0))
    keys.control_changes.append(pretty_midi.ControlChange(64, 127, 0.5))
    keys.control_changes.append(pretty_midi.ControlChange(64, 0, 1.9))
    t = 0.0
    while t < seconds:
        root = rng.choice([48, 50, 53, 55, 57])
        for interval in (0, 4, 7):
            keys.notes.append(
                pretty_midi.Note(rng.randint(60, 110), root + 12 + interval, t, t + 0.45)
            )
        bass.notes.append(pretty_midi.Note(90, root - 12, t, t + 0.4))
        guitar.notes.append(pretty_midi.Note(80, root + 7, t + 0.25, t + 0.5))
        drums.notes.append(pretty_midi.Note(100, 36 if int(t * 2) % 2 == 0 else 38, t, t + 0.1))
        drums.notes.append(pretty_midi.Note(70, 42, t + 0.25, t + 0.3))
        voice.notes.append(
            pretty_midi.Note(85, root + 24 + rng.choice([2, 5, 9]), t + 0.1, t + 0.45)
        )
        strings.notes.append(pretty_midi.Note(60, root + 12, t, t + 0.5))
        t += 0.5
    # Uma nota longa que atravessa o início e outra que atravessa o fim do trecho de teste.
    keys.notes.append(pretty_midi.Note(100, 84, 1.5, 2.6))
    keys.notes.append(pretty_midi.Note(100, 86, 5.7, 6.8))
    midi.instruments.extend([keys, drums, bass, guitar, voice, strings])
    return midi
