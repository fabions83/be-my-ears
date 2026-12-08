import json
from pathlib import Path

import pytest

from be_my_ears.eval.cli import build_parser, make_transcriber
from be_my_ears.eval.dataset import RenderedExcerpt, Scenario
from be_my_ears.eval.gm import Timbre
from be_my_ears.eval.runner import evaluate
from be_my_ears.notes import Note

REF = [Note(0.0, 0.5, 60, 100), Note(1.0, 1.5, 64, 100)]


class HalfTranscriber:
    """Acerta só a primeira nota no cenário B e tudo no A."""

    name = "half"

    def transcribe(self, audio_path: Path) -> list[Note]:
        return REF if audio_path.name == "A.wav" else REF[:1]


def excerpts(tmp_path: Path) -> list[RenderedExcerpt]:
    return [
        RenderedExcerpt(
            f"{t.value}-01",
            t,
            {s: tmp_path / t.value / f"{s.value}.wav" for s in Scenario},
            REF,
        )
        for t in (Timbre.PIANO, Timbre.SYNTH)
    ]


def test_report_by_scenario_and_timbre(tmp_path: Path) -> None:
    report = evaluate(HalfTranscriber(), excerpts(tmp_path), context={"k": "v"})
    assert report.summary(Scenario.A).f1 == 1.0
    assert report.summary(Scenario.B).recall == 0.5
    assert report.summary(Scenario.B, Timbre.SYNTH).precision == 1.0
    assert report.timbres() == [Timbre.PIANO, Timbre.SYNTH]

    markdown = report.to_markdown()
    assert "| B — mix com banda | todos | 2 | 1,000 | 0,500 | 0,667 |" in markdown
    assert "organ" not in markdown

    data = json.loads(report.to_json())
    assert data["transcriber"] == "half"
    assert data["summary"]["B"]["piano"]["recall"] == 0.5
    assert len(data["excerpts"]) == 4


def test_oracle_through_registry(tmp_path: Path) -> None:
    items = excerpts(tmp_path)
    report = evaluate(make_transcriber("oracle", items), items)
    assert all(report.summary(s).f1 == 1.0 for s in Scenario)


def test_cli_run_defaults() -> None:
    args = build_parser().parse_args(["run"])
    assert args.transcriber == "oracle"
    assert args.limit is None


@pytest.mark.parametrize("argv", [[], ["run", "--limit", "0"], ["run", "--limit", "-1"]])
def test_cli_rejects_bad_usage(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(argv)
