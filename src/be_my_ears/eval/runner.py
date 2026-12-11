"""Roda um transcritor nos trechos e agrega o F1 por cenário e por timbre."""

from __future__ import annotations

import json
import time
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
    seconds: float  # tempo de `transcribe` no trecho (separação + transcrição)


@dataclass(frozen=True)
class Report:
    transcriber: str  # o nome passado na CLI (`--transcriber`), ex.: `basic-pitch`
    model: str  # o `name` do transcritor, com a versão do modelo, ex.: `basic-pitch-0.4.0`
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

    def scenarios(self) -> list[Scenario]:
        present = {r.scenario for r in self.results}
        return [s for s in Scenario if s in present]

    def mean_seconds(self, scenario: Scenario, timbre: Timbre | None = None) -> float:
        times = [
            r.seconds
            for r in self.results
            if r.scenario == scenario and (timbre is None or r.timbre == timbre)
        ]
        if not times:
            raise ValueError("nenhum trecho para agregar")
        return sum(times) / len(times)

    def timbres(self, scenario: Scenario | None = None) -> list[Timbre]:
        """Timbres com algum trecho (no cenário pedido, ou em qualquer um)."""
        present = {r.timbre for r in self.results if scenario is None or r.scenario == scenario}
        return [t for t in Timbre if t in present]

    def to_json(self) -> str:
        summary = {
            s.value: {
                "all": self._summary_dict(s, None),
                **{t.value: self._summary_dict(s, t) for t in self.timbres(s)},
            }
            for s in self.scenarios()
        }
        excerpts = [
            {
                "id": r.id,
                "timbre": r.timbre.value,
                "scenario": r.scenario.value,
                "reference_notes": r.reference_notes,
                "estimated_notes": r.estimated_notes,
                **_scores_dict(r.scores),
                "seconds": round(r.seconds, 3),
            }
            for r in self.results
        ]
        data = {
            "transcriber": self.transcriber,
            "model": self.model,
            "context": self.context,
            "summary": summary,
            "excerpts": excerpts,
        }
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    def _summary_dict(self, scenario: Scenario, timbre: Timbre | None) -> dict[str, float]:
        return {
            **_scores_dict(self.summary(scenario, timbre)),
            "seconds_mean": round(self.mean_seconds(scenario, timbre), 3),
        }

    def to_markdown(self) -> str:
        excerpts = len({r.id for r in self.results})
        lines = [
            f"Transcritor: `{self.transcriber}` (`{self.model}`) — {excerpts} trechos",
            "",
            "| Cenário | Timbre | Trechos | Precisão | Revocação | F1 | Tempo médio (s) |",
            "|---|---|---|---|---|---|---|",
        ]
        for scenario in self.scenarios():
            rows: list[tuple[str, Timbre | None]] = [("todos", None)]
            rows += [(t.value, t) for t in self.timbres(scenario)]
            for label, timbre in rows:
                n = sum(
                    1
                    for r in self.results
                    if r.scenario == scenario and (timbre is None or r.timbre == timbre)
                )
                s = self.summary(scenario, timbre)
                lines.append(
                    f"| {_SCENARIO_LABEL[scenario]} | {label} | {n} | "
                    f"{_fmt(s.precision)} | {_fmt(s.recall)} | {_fmt(s.f1)} | "
                    f"{_fmt(self.mean_seconds(scenario, timbre), 1)} |"
                )
        return "\n".join(lines) + "\n"


_SCENARIO_LABEL = {Scenario.A: "A — teclado isolado", Scenario.B: "B — mix com banda"}


def _fmt(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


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
    scenarios: Sequence[Scenario] = tuple(Scenario),
    context: dict[str, str] | None = None,
    name: str | None = None,
    warmup: bool = True,
) -> Report:
    """Roda `transcriber` em cada trecho, nos cenários pedidos (padrão: todos, na ordem do enum).

    `name` é o nome do transcritor no relatório (na CLI, o de `--transcriber`; padrão: o `name`
    do transcritor). Com `warmup`, uma transcrição do primeiro trecho roda antes, sem medir e
    sem entrar no relatório: o primeiro trecho não paga o aquecimento do runtime (onnxruntime,
    PyTorch) no tempo.
    """
    if not excerpts:
        raise ValueError("nenhum trecho para avaliar")
    if not scenarios:
        raise ValueError("nenhum cenário para avaliar")
    ordered = [s for s in Scenario if s in scenarios]
    if warmup:
        transcriber.transcribe(excerpts[0].audio[ordered[0]])
    results: list[ExcerptResult] = []
    for scenario in ordered:
        for excerpt in excerpts:
            started = time.perf_counter()
            estimate = transcriber.transcribe(excerpt.audio[scenario])
            seconds = time.perf_counter() - started
            results.append(
                ExcerptResult(
                    id=excerpt.id,
                    timbre=excerpt.timbre,
                    scenario=scenario,
                    reference_notes=len(excerpt.reference),
                    estimated_notes=len(estimate),
                    scores=note_scores(excerpt.reference, estimate),
                    seconds=seconds,
                )
            )
    return Report(name or transcriber.name, transcriber.name, tuple(results), dict(context or {}))
