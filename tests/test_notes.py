from pathlib import Path

import pytest

from be_my_ears.notes import Note, notes_from_json, read_notes, sorted_notes, write_notes


def test_roundtrip_json(tmp_path: Path) -> None:
    notes = [Note(1.0, 1.5, 60, 100), Note(0.5, 0.75, 64, 80)]
    path = tmp_path / "notes.json"
    write_notes(path, notes)
    assert read_notes(path) == sorted_notes(notes)


@pytest.mark.parametrize(
    "args",
    [
        (0.0, 1.0, 128, 100),
        (0.0, 1.0, 60, 0),
        (-0.1, 1.0, 60, 100),
        (1.0, 1.0, 60, 100),
        (float("nan"), 1.0, 60, 100),
    ],
)
def test_invalid_note(args: tuple[float, float, int, int]) -> None:
    with pytest.raises(ValueError):
        Note(*args)


@pytest.mark.parametrize(
    "text",
    [
        "[]",
        '{"notes": 1}',
        '{"notes": [[0, 1, 60]]}',
        '{"notes": [[0, 1, "60", 100]]}',
        '{"notes": [[0, 1, true, 100]]}',
    ],
)
def test_malformed_json(text: str) -> None:
    with pytest.raises(ValueError):
        notes_from_json(text)
