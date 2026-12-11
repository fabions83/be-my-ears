"""Geração dos trechos do eval: MIDI → gabarito + áudio dos cenários A e B."""

from __future__ import annotations

import dataclasses
import hashlib
import importlib.metadata
import json
import shutil
import warnings
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import pretty_midi

from be_my_ears.download import file_lock, sha256_file
from be_my_ears.eval import render
from be_my_ears.eval.excerpt import build_excerpt_midis, notes_of, write_and_reload
from be_my_ears.eval.fetch import fetch_all, midi_path, soundfont_path
from be_my_ears.eval.gm import Timbre
from be_my_ears.eval.manifest import ExcerptSpec, Manifest
from be_my_ears.notes import Note, read_notes, write_notes

# Mude quando o corte, a renderização ou a mixagem mudarem: invalida o cache dos trechos.
RENDER_VERSION = 6


class Scenario(StrEnum):
    A = "A"  # teclado isolado
    B = "B"  # mix com banda


@dataclass(frozen=True)
class RenderedExcerpt:
    id: str
    timbre: Timbre
    audio: dict[Scenario, Path]
    reference: list[Note]


def build_excerpt(
    midi: pretty_midi.PrettyMIDI,
    spec: ExcerptSpec,
    *,
    duration: float,
    soundfont: Path,
    out_dir: Path,
) -> RenderedExcerpt:
    """Gera os MIDIs, o gabarito e os WAVs de um trecho em `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    keys, band = build_excerpt_midis(
        midi,
        keyboard_track=spec.keyboard_track,
        voice_track=spec.voice_track,
        band_tracks=spec.band_tracks,
        start=spec.start,
        duration=duration,
    )
    written = len(notes_of(keys))
    keys = write_and_reload(keys, out_dir / "keys.mid")
    write_and_reload(band, out_dir / "band.mid")
    reference = notes_of(keys)
    if len(reference) != written:
        # O MIDI renderizado teria notas fora do gabarito (ou o contrário).
        raise ValueError(f"{spec.id}: {written} notas gravadas, {len(reference)} relidas")
    write_notes(out_dir / "reference.json", reference)

    keys_audio = render.render_midi(out_dir / "keys.mid", soundfont, duration)
    band_audio = render.render_midi(out_dir / "band.mid", soundfont, duration)
    audio = {Scenario.A: out_dir / "A.wav", Scenario.B: out_dir / "B.wav"}
    render.write_wav(audio[Scenario.A], render.scenario_a(keys_audio))
    render.write_wav(audio[Scenario.B], render.scenario_b(keys_audio, band_audio))
    return RenderedExcerpt(spec.id, spec.timbre, audio, reference)


_RENDERED_FILES = ("A.wav", "B.wav", "reference.json")


def _load_rendered(spec: ExcerptSpec, out_dir: Path) -> RenderedExcerpt:
    audio = {Scenario.A: out_dir / "A.wav", Scenario.B: out_dir / "B.wav"}
    return RenderedExcerpt(spec.id, spec.timbre, audio, read_notes(out_dir / "reference.json"))


def _cache_key(spec: ExcerptSpec, manifest: Manifest, fluidsynth: str) -> str:
    payload = {
        "render_version": RENDER_VERSION,
        "excerpt_seconds": manifest.excerpt_seconds,
        "soundfont": manifest.soundfont.member_sha256,
        "fluidsynth": fluidsynth,
        "pretty_midi": importlib.metadata.version("pretty_midi"),
        "spec": dataclasses.asdict(spec),
    }
    blob = json.dumps(payload, sort_keys=True).encode()
    return hashlib.sha256(blob).hexdigest()[:12]


def build_dataset(
    manifest: Manifest, data_dir: Path, *, limit: int | None = None, log: bool = True
) -> list[RenderedExcerpt]:
    """Baixa o que faltar, gera os trechos que não estão no cache e devolve todos.

    O `data_dir` pode ser compartilhado entre rodadas (ex.: dois `eval-runner`s no mesmo
    checkout): a geração segura uma trava nele, e a segunda rodada espera e usa o cache pronto.
    """
    with file_lock(data_dir / "rendered", log=log):
        return _build_dataset_locked(manifest, data_dir, limit=limit, log=log)


def _build_dataset_locked(
    manifest: Manifest, data_dir: Path, *, limit: int | None, log: bool
) -> list[RenderedExcerpt]:
    fetch_all(manifest, data_dir, log=log)
    soundfont = soundfont_path(data_dir, manifest)
    fluidsynth = render.fluidsynth_version()
    specs = manifest.excerpts if limit is None else manifest.excerpts[:limit]
    rendered: list[RenderedExcerpt] = []
    for spec in specs:
        out_dir = data_dir / "rendered" / f"{spec.id}-{_cache_key(spec, manifest, fluidsynth)}"
        done = out_dir / "done"
        if done.is_file() and all((out_dir / f).is_file() for f in _RENDERED_FILES):
            excerpt = _load_rendered(spec, out_dir)
        else:
            if log:
                print(f"gerando {spec.id}…", flush=True)
            shutil.rmtree(out_dir, ignore_errors=True)
            source = midi_path(data_dir, spec.sha256)
            if sha256_file(source) != spec.sha256:
                raise ValueError(f"MIDI de {spec.id} não confere com o SHA-256 do manifesto")
            with warnings.catch_warnings():
                # Muitos MIDIs do Lakh têm eventos de tempo fora da faixa 0; o pretty_midi avisa.
                warnings.simplefilter("ignore", RuntimeWarning)
                midi = pretty_midi.PrettyMIDI(source)
            excerpt = build_excerpt(
                midi,
                spec,
                duration=manifest.excerpt_seconds,
                soundfont=soundfont,
                out_dir=out_dir,
            )
            done.write_text("ok\n", encoding="utf-8")
        if len(excerpt.reference) != spec.keyboard_notes:
            raise ValueError(
                f"{spec.id}: gabarito com {len(excerpt.reference)} notas, "
                f"o manifesto espera {spec.keyboard_notes}"
            )
        rendered.append(excerpt)
    return rendered
