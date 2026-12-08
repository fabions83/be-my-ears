"""Roda um transcritor nos trechos e agrega o F1 por cenário e por timbre."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from be_my_ears.eval.dataset import RenderedExcerpt, Scenario
from be_my_ears.eval.gm import Timbre
from be_my_ears.eval.metrics import Scores, mean_scores, note_scores
from be_my_ears.transcription import Transcriber


@dataclass(frozen=True)
class ExcerptResult:
    id: str
    timbre: Timbre
    scenario: Scenario
    reference_notes: int
    estimated_notes: int
    scores: Scores


@dataclass(frozen=True)
class Report:
    transcriber: str
    results: tuple[ExcerptResult, ...]
    context: dict[str, str]

    def summary(self, scenario: Scenario, timbre: Timbre | None = None) -> Scores:
        return mean_scores(
            [
                r.scores
                for r in self.results
                if r.scenario == scenario and (timbre is None or r.timbre == timbre)
            ]
        )

    def timbres(self) -> list[Timbre]:
        present = {r.timbre for r in self.results}
        return [t for t in Timbre if t in present]

    def to_json(self) -> str:
        summary = {
            s.value: {
                "all": _scores_dict(self.summary(s)),
                **{t.value: _scores_dict(self.summary(s, t)) for t in self.timbres()},
            }
            for s in Scenario
        }
        excerpts = [
            {
                "id": r.id,
                "timbre": r.timbre.value,
                "scenario": r.scenario.value,
                "reference_notes": r.reference_notes,
                "estimated_notes": r.estimated_notes,
                **_scores_dict(r.scores),
            }
            for r in self.results
        ]
        data = {
            "transcriber": self.transcriber,
            "context": self.context,
            "summary": summary,
            "excerpts": excerpts,
        }
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    def to_markdown(self) -> str:
        lines = [
            f"Transcritor: `{self.transcriber}` — {len(self.results) // len(Scenario)} trechos",
            "",
            "| Cenário | Timbre | Trechos | Precisão | Revocação | F1 |",
            "|---|---|---|---|---|---|",
        ]
        for scenario in Scenario:
            rows: list[tuple[str, Timbre | None]] = [("todos", None)]
            rows += [(t.value, t) for t in self.timbres()]
            for label, timbre in rows:
                n = sum(
                    1
                    for r in self.results
                    if r.scenario == scenario and (timbre is None or r.timbre == timbre)
                )
                s = self.summary(scenario, timbre)
                lines.append(
                    f"| {_SCENARIO_LABEL[scenario]} | {label} | {n} | "
                    f"{_fmt(s.precision)} | {_fmt(s.recall)} | {_fmt(s.f1)} |"
                )
        return "\n".join(lines) + "\n"


_SCENARIO_LABEL = {Scenario.A: "A — teclado isolado", Scenario.B: "B — mix com banda"}


def _fmt(value: float) -> str:
    return f"{value:.3f}".replace(".", ",")


def _scores_dict(scores: Scores) -> dict[str, float]:
    return {
        "precision": round(scores.precision, 6),
        "recall": round(scores.recall, 6),
        "f1": round(scores.f1, 6),
    }


def evaluate(
    transcriber: Transcriber,
    excerpts: Sequence[RenderedExcerpt],
    *,
    context: dict[str, str] | None = None,
) -> Report:
    if not excerpts:
        raise ValueError("nenhum trecho para avaliar")
    results: list[ExcerptResult] = []
    for scenario in Scenario:
        for excerpt in excerpts:
            estimate = transcriber.transcribe(excerpt.audio[scenario])
            results.append(
                ExcerptResult(
                    id=excerpt.id,
                    timbre=excerpt.timbre,
                    scenario=scenario,
                    reference_notes=len(excerpt.reference),
                    estimated_notes=len(estimate),
                    scores=note_scores(excerpt.reference, estimate),
                )
            )
    return Report(transcriber.name, tuple(results), dict(context or {}))
