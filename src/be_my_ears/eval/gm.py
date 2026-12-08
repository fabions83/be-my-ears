"""Classificação das faixas MIDI pelos programas General MIDI (numeração 0-127)."""

from __future__ import annotations

import re
from enum import StrEnum


class Timbre(StrEnum):
    """Famílias de teclado do eval (SPEC §3.1: piano, órgão e synth)."""

    PIANO = "piano"
    ORGAN = "organ"
    SYNTH = "synth"


# Pianos acústicos e elétricos (0-5). Cravo (6) e clavinete (7) ficam de fora.
PIANO_PROGRAMS = range(0, 6)
# Drawbar, percussive, rock, church e reed organ (16-20). Acordeão e gaita (21-23) ficam de fora.
ORGAN_PROGRAMS = range(16, 21)
# Synth lead (80-87) e synth pad (88-95).
SYNTH_LEAD_PROGRAMS = range(80, 88)
SYNTH_PAD_PROGRAMS = range(88, 96)

GUITAR_PROGRAMS = range(24, 32)
BASS_PROGRAMS = range(32, 40)
# Choir aahs, voice oohs e synth voice.
VOICE_PROGRAMS = range(52, 55)

# Timbre da voz substituta no cenário B: "Voice Oohs" (GM 54, 1-based).
VOICE_SUBSTITUTE_PROGRAM = 53

_VOICE_NAME = re.compile(r"vocal|voice|vox|melod|sing|lead\s*voc", re.IGNORECASE)


def keyboard_timbre(program: int, is_drum: bool) -> Timbre | None:
    if is_drum:
        return None
    if program in PIANO_PROGRAMS:
        return Timbre.PIANO
    if program in ORGAN_PROGRAMS:
        return Timbre.ORGAN
    if program in SYNTH_LEAD_PROGRAMS or program in SYNTH_PAD_PROGRAMS:
        return Timbre.SYNTH
    return None


def is_guitar(program: int, is_drum: bool) -> bool:
    return not is_drum and program in GUITAR_PROGRAMS


def is_bass(program: int, is_drum: bool) -> bool:
    return not is_drum and program in BASS_PROGRAMS


def looks_like_voice(program: int, is_drum: bool, name: str) -> bool:
    """Faixa que parece ser a melodia da voz: pelo nome ou por um programa de voz."""
    if is_drum:
        return False
    return program in VOICE_PROGRAMS or bool(_VOICE_NAME.search(name))
