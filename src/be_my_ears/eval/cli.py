"""Linha de comando do eval: `uv run bme-eval` (veja `--help`)."""

from __future__ import annotations

import argparse
import importlib.metadata
import io
import json
import platform
import tempfile
import time
import warnings
from collections.abc import Callable, Mapping, Sequence
from hashlib import sha256
from pathlib import Path

import pretty_midi

from be_my_ears.eval import render
from be_my_ears.eval.candidates import CANDIDATES, TranscriberFactory
from be_my_ears.eval.dataset import RenderedExcerpt, Scenario, build_dataset
from be_my_ears.eval.excerpt import build_excerpt_midis, notes_of, write_and_reload
from be_my_ears.eval.fetch import fetch_all
from be_my_ears.eval.manifest import load_manifest
from be_my_ears.eval.oracle import OracleTranscriber
from be_my_ears.eval.runner import evaluate
from be_my_ears.eval.select import iter_archive_midis, select, to_manifest_entries
from be_my_ears.transcription import Transcriber

DEFAULT_DATA_DIR = Path("data/cache/eval")


ORACLE = "oracle"

# Transcritores candidatos (M1b, `candidates.py`). A fábrica só recebe o diretório de modelos,
# para que nenhum candidato veja o gabarito; só o oráculo (abaixo) recebe.
TRANSCRIBERS: dict[str, TranscriberFactory] = dict(CANDIDATES)

# Pacotes dos modelos cujas versões vão no contexto do resultado (SPEC §4).
MODEL_PACKAGES = (
    "basic-pitch",
    "demucs",
    "librosa",
    "onnxruntime",
    "piano-transcription-inference",
    "torch",
)


def make_transcriber(
    name: str, excerpts: Sequence[RenderedExcerpt], *, models_dir: Path
) -> Transcriber:
    if name == ORACLE:
        return OracleTranscriber({p: e.reference for e in excerpts for p in e.audio.values()})
    return TRANSCRIBERS[name](models_dir)


def model_versions() -> dict[str, str]:
    """Versões instaladas dos pacotes de modelos (os ausentes ficam de fora)."""
    versions: dict[str, str] = {}
    for package in MODEL_PACKAGES:
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            continue
    return versions


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("precisa ser um inteiro maior que zero")
    return value


def _run(args: argparse.Namespace) -> int:
    manifest = load_manifest()
    data_dir: Path = args.data_dir
    started = time.monotonic()
    models_dir: Path = args.models_dir or data_dir.parent / "models"
    if args.transcriber == ORACLE:
        excerpts = build_dataset(manifest, data_dir, limit=args.limit)
        transcriber = make_transcriber(ORACLE, excerpts, models_dir=models_dir)
    else:
        # O candidato carrega antes do dataset: sem o extra `models`, falha antes de baixar.
        transcriber = make_transcriber(args.transcriber, [], models_dir=models_dir)
        excerpts = build_dataset(manifest, data_dir, limit=args.limit)
    context = {
        "manifest_version": str(manifest.version),
        "fluidsynth": render.fluidsynth_version(),
        "python": platform.python_version(),
        **model_versions(),
    }
    scenarios = [Scenario(s) for s in args.scenario] if args.scenario else list(Scenario)
    report = evaluate(transcriber, excerpts, scenarios=scenarios, context=context)
    print()
    print(report.to_markdown())
    print(f"tempo total: {time.monotonic() - started:.1f} s")
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report.to_json(), encoding="utf-8")
        print(f"resultado em {args.output}")
    return 0


def _fetch(args: argparse.Namespace) -> int:
    fetch_all(load_manifest(), args.data_dir)
    print("dados do eval baixados e verificados")
    return 0


def _select(args: argparse.Namespace) -> int:
    duration = load_manifest().excerpt_seconds
    chosen = select(args.archive, duration=duration)
    counts: list[int] = []
    midis = _load_from_archive(args.archive, {c.source: c.sha256 for c in chosen})
    with tempfile.TemporaryDirectory(prefix="bme-select-") as tmp:
        for c in chosen:
            midi = midis[c.sha256]
            keys, _ = build_excerpt_midis(
                midi,
                keyboard_track=c.keyboard_track,
                voice_track=c.voice_track,
                band_tracks=c.band_tracks,
                start=c.start,
                duration=duration,
            )
            counts.append(len(notes_of(write_and_reload(keys, Path(tmp) / "keys.mid"))))
    print(json.dumps(to_manifest_entries(chosen, counts), indent=2, ensure_ascii=False))
    return 0


def _load_from_archive(
    archive: Path, members: Mapping[str, str]
) -> dict[str, pretty_midi.PrettyMIDI]:
    """Lê numa só passada os MIDIs pedidos (nome no pacote → SHA-256), indexados pelo SHA-256.

    Só vale o membro com o nome e o SHA-256 pedidos: um nome repetido no pacote não troca o MIDI.
    """
    found: dict[str, pretty_midi.PrettyMIDI] = {}
    for name, data in iter_archive_midis(archive):
        digest = sha256(data).hexdigest()
        if members.get(name) != digest:
            continue
        with warnings.catch_warnings():
            # Muitos MIDIs do Lakh têm eventos de tempo fora da faixa 0; o pretty_midi avisa.
            warnings.simplefilter("ignore", RuntimeWarning)
            found[digest] = pretty_midi.PrettyMIDI(io.BytesIO(data))
    missing = sorted(name for name, digest in members.items() if digest not in found)
    if missing:
        raise ValueError(f"membros ausentes no pacote: {missing}")
    return found


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bme-eval",
        description="Eval sintético do be-my-ears: F1 de notas nos cenários A e B (SPEC §5.2).",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help=f"onde ficam downloads e trechos (padrão: {DEFAULT_DATA_DIR}, relativo ao diretório "
        "atual; rode da raiz do repo)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="baixa, gera os trechos e mede o F1")
    run.add_argument("--transcriber", choices=[ORACLE, *sorted(TRANSCRIBERS)], default=ORACLE)
    run.add_argument(
        "--limit", type=_positive_int, default=None, help="usa só os N primeiros trechos"
    )
    run.add_argument(
        "--scenario",
        action="append",
        choices=[s.value for s in Scenario],
        help="roda só este cenário (repita para mais de um; padrão: todos)",
    )
    run.add_argument(
        "--models-dir",
        type=Path,
        default=None,
        help="onde ficam os pesos dos modelos (padrão: a pasta `models` ao lado do --data-dir)",
    )
    run.add_argument("--output", type=Path, default=None, help="grava o resultado em JSON")
    run.set_defaults(func=_run)

    fetch = sub.add_parser("fetch", help="só baixa e verifica os dados")
    fetch.set_defaults(func=_fetch)

    sel = sub.add_parser("select", help="(manutenção) escolhe os trechos a partir do clean_midi")
    sel.add_argument("archive", type=Path, help="caminho do clean_midi.tar.gz do Lakh")
    sel.set_defaults(func=_select)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    func: Callable[[argparse.Namespace], int] = args.func
    return func(args)


if __name__ == "__main__":
    raise SystemExit(main())
