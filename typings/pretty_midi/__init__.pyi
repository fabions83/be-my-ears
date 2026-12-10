# Stub mínimo do pretty_midi: só o que o be-my-ears usa.
from pathlib import Path
from typing import BinaryIO

class Note:
    velocity: int
    pitch: int
    start: float
    end: float
    def __init__(self, velocity: int, pitch: int, start: float, end: float) -> None: ...

class PitchBend:
    pitch: int
    time: float
    def __init__(self, pitch: int, time: float) -> None: ...

class ControlChange:
    number: int
    value: int
    time: float
    def __init__(self, number: int, value: int, time: float) -> None: ...

class Text:
    text: str
    time: float
    def __init__(self, text: str, time: float) -> None: ...

class Instrument:
    program: int
    is_drum: bool
    name: str
    notes: list[Note]
    pitch_bends: list[PitchBend]
    control_changes: list[ControlChange]
    def __init__(self, program: int, is_drum: bool = ..., name: str = ...) -> None: ...

class PrettyMIDI:
    instruments: list[Instrument]
    text_events: list[Text]
    resolution: int
    def __init__(
        self,
        midi_file: str | Path | BinaryIO | None = ...,
        resolution: int = ...,
        initial_tempo: float = ...,
    ) -> None: ...
    def get_end_time(self) -> float: ...
    def write(self, filename: str | Path) -> None: ...

def note_number_to_hz(note_number: float) -> float: ...
def program_to_instrument_name(program_number: int) -> str: ...
