import pytest

from be_my_ears.eval.metrics import Scores, mean_scores, note_scores
from be_my_ears.notes import Note

REF = [Note(0.0, 0.5, 60, 100), Note(0.5, 1.0, 64, 100), Note(1.0, 1.5, 67, 100)]


def shifted(notes: list[Note], seconds: float) -> list[Note]:
    return [Note(n.onset + seconds, n.offset + seconds, n.pitch, n.velocity) for n in notes]


def test_perfect() -> None:
    assert note_scores(REF, REF) == Scores(1.0, 1.0, 1.0)


def test_onset_tolerance_is_50ms() -> None:
    assert note_scores(REF, shifted(REF, 0.049)).f1 == 1.0
    assert note_scores(REF, shifted(REF, 0.051)).f1 == 0.0


def test_pitch_must_be_exact() -> None:
    est = [Note(n.onset, n.offset, n.pitch + 1, n.velocity) for n in REF]
    assert note_scores(REF, est).f1 == 0.0


def test_offset_is_ignored() -> None:
    est = [Note(n.onset, n.onset + 0.05, n.pitch, n.velocity) for n in REF]
    assert note_scores(REF, est).f1 == 1.0


def test_partial() -> None:
    est = [*REF[:2], Note(2.0, 2.5, 72, 100), Note(3.0, 3.5, 72, 100)]
    s = note_scores(REF, est)
    assert s.precision == pytest.approx(0.5)
    assert s.recall == pytest.approx(2 / 3)
    assert s.f1 == pytest.approx(2 * 0.5 * (2 / 3) / (0.5 + 2 / 3))


def test_empty_estimate_scores_zero() -> None:
    assert note_scores(REF, []) == Scores(0.0, 0.0, 0.0)


def test_empty_reference_is_an_error() -> None:
    with pytest.raises(ValueError):
        note_scores([], REF)


def test_mean_is_per_excerpt() -> None:
    assert mean_scores([Scores(1.0, 1.0, 1.0), Scores(0.0, 0.5, 0.0)]) == Scores(0.5, 0.75, 0.5)
