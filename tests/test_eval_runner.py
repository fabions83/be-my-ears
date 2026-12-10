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
    assert "| B — mix com banda | todos | 2 | 1,000 | 0,500 | 0,667 | " in markdown
    assert "organ" not in markdown

    data = json.loads(report.to_json())
    assert data["transcriber"] == "half"
    assert data["summary"]["B"]["piano"]["recall"] == 0.5
    assert len(data["excerpts"]) == 4
    assert all(e["seconds"] >= 0 for e in data["excerpts"])
    assert data["summary"]["A"]["all"]["seconds_mean"] >= 0


def test_only_requested_scenarios_run(tmp_path: Path) -> None:
    seen: list[str] = []

    class Recorder(HalfTranscriber):
        def transcribe(self, audio_path: Path) -> list[Note]:
            seen.append(audio_path.name)
            return super().transcribe(audio_path)

    report = evaluate(Recorder(), excerpts(tmp_path), scenarios=[Scenario.B])
    assert seen == ["B.wav", "B.wav"]
    assert report.scenarios() == [Scenario.B]
    assert "A — teclado isolado" not in report.to_markdown()
    assert "Transcritor: `half` — 2 trechos" in report.to_markdown()
    assert list(json.loads(report.to_json())["summary"]) == ["B"]


def test_evaluate_rejects_no_scenario(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="cenário"):
        evaluate(HalfTranscriber(), excerpts(tmp_path), scenarios=[])


def test_oracle_through_registry(tmp_path: Path) -> None:
    items = excerpts(tmp_path)
    report = evaluate(make_transcriber("oracle", items, models_dir=tmp_path / "models"), items)
    assert all(report.summary(s).f1 == 1.0 for s in Scenario)


def test_cli_run_defaults() -> None:
    args = build_parser().parse_args(["run"])
    assert args.transcriber == "oracle"
    assert args.limit is None
    assert args.scenario is None
    assert args.models_dir is None


def test_cli_accepts_candidates_and_scenarios() -> None:
    argv = ["run", "--transcriber", "htdemucs-other+basic-pitch", "--scenario", "B"]
    args = build_parser().parse_args(argv)
    assert args.transcriber == "htdemucs-other+basic-pitch"
    assert args.scenario == ["B"]


@pytest.mark.parametrize(
    "argv",
    [[], ["run", "--limit", "0"], ["run", "--limit", "-1"], ["run", "--scenario", "C"]],
)
def test_cli_rejects_bad_usage(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(argv)


def test_candidate_loads_before_the_dataset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sem o extra `models`, o candidato falha antes de baixar e gerar os trechos."""
    from be_my_ears.eval import cli
    from be_my_ears.models import MissingModelDependency

    def missing(models_dir: Path) -> HalfTranscriber:
        raise MissingModelDependency("sem o extra")

    def no_dataset(*args: object, **kwargs: object) -> list[RenderedExcerpt]:
        raise AssertionError("não devia gerar o dataset")

    monkeypatch.setitem(cli.TRANSCRIBERS, "basic-pitch", missing)
    monkeypatch.setattr(cli, "build_dataset", no_dataset)
    with pytest.raises(MissingModelDependency):
        cli.main(["--data-dir", str(tmp_path / "eval"), "run", "--transcriber", "basic-pitch"])
