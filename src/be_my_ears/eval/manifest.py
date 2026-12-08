"""Manifesto do eval: fontes fixadas (URLs + SHA-256) e a lista fixa de trechos.

O manifesto versionado (`manifest.json`, ao lado deste módulo) é o que torna o eval
reprodutível: os MIDIs, o soundfont e os trechos ficam fixados por hash (SPEC §4).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from importlib import resources
from typing import cast

from be_my_ears.eval.gm import Timbre

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_EXCERPT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


@dataclass(frozen=True)
class RemoteFile:
    """Arquivo baixado da internet, verificado por SHA-256 antes de ser usado."""

    urls: tuple[str, ...]
    sha256: str
    size: int
    license: str


@dataclass(frozen=True)
class SoundfontSource:
    package: RemoteFile
    member: str
    member_sha256: str


@dataclass(frozen=True)
class ExcerptSpec:
    """Um trecho do eval: qual MIDI, quais faixas e qual janela de tempo.

    Os índices de faixa são posições em `PrettyMIDI.instruments` (pretty_midi fixado no
    `uv.lock`). `keyboard_notes` é o número de notas esperado no gabarito, conferido ao gerar.
    """

    id: str
    timbre: Timbre
    source: str
    sha256: str
    keyboard_track: int
    voice_track: int
    band_tracks: tuple[int, ...]
    start: float
    keyboard_notes: int


@dataclass(frozen=True)
class Manifest:
    version: int
    excerpt_seconds: float
    midi_archive: RemoteFile
    soundfont: SoundfontSource
    excerpts: tuple[ExcerptSpec, ...]


def load_manifest() -> Manifest:
    text = resources.files("be_my_ears.eval").joinpath("manifest.json").read_text("utf-8")
    return parse_manifest(text)


def parse_manifest(text: str) -> Manifest:
    data = _obj(json.loads(text), "manifesto")
    sources = _obj(data.get("sources"), "sources")
    soundfont = _obj(sources.get("soundfont"), "sources.soundfont")
    excerpts = tuple(_excerpt(e) for e in _list(data.get("excerpts"), "excerpts"))
    ids = [e.id for e in excerpts]
    if len(set(ids)) != len(ids):
        raise ValueError("manifesto com id de trecho repetido")
    return Manifest(
        version=_int(data.get("version"), "version"),
        excerpt_seconds=_float(data.get("excerpt_seconds"), "excerpt_seconds"),
        midi_archive=_remote(sources.get("midi_archive"), "sources.midi_archive"),
        soundfont=SoundfontSource(
            package=_remote(soundfont.get("package"), "sources.soundfont.package"),
            member=_str(soundfont.get("member"), "sources.soundfont.member"),
            member_sha256=_sha(soundfont.get("member_sha256"), "sources.soundfont.member_sha256"),
        ),
        excerpts=excerpts,
    )


def _remote(value: object, what: str) -> RemoteFile:
    data = _obj(value, what)
    urls = tuple(_str(u, f"{what}.urls") for u in _list(data.get("urls"), f"{what}.urls"))
    if not urls or not all(u.startswith(("https://", "http://")) for u in urls):
        raise ValueError(f"{what}.urls precisa ter URLs http(s)")
    return RemoteFile(
        urls=urls,
        sha256=_sha(data.get("sha256"), f"{what}.sha256"),
        size=_int(data.get("size"), f"{what}.size"),
        license=_str(data.get("license"), f"{what}.license"),
    )


def _excerpt(value: object) -> ExcerptSpec:
    data = _obj(value, "trecho")
    excerpt_id = _str(data.get("id"), "id")
    if not _EXCERPT_ID.match(excerpt_id):
        raise ValueError(f"id de trecho inválido: {excerpt_id!r}")
    band = tuple(_int(t, "band_tracks") for t in _list(data.get("band_tracks"), "band_tracks"))
    return ExcerptSpec(
        id=excerpt_id,
        timbre=Timbre(_str(data.get("timbre"), "timbre")),
        source=_str(data.get("source"), "source"),
        sha256=_sha(data.get("sha256"), "sha256"),
        keyboard_track=_int(data.get("keyboard_track"), "keyboard_track"),
        voice_track=_int(data.get("voice_track"), "voice_track"),
        band_tracks=band,
        start=_float(data.get("start"), "start"),
        keyboard_notes=_int(data.get("keyboard_notes"), "keyboard_notes"),
    )


def _obj(value: object, what: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"{what} precisa ser um objeto")
    return cast(dict[str, object], value)


def _list(value: object, what: str) -> list[object]:
    if not isinstance(value, list):
        raise ValueError(f"{what} precisa ser uma lista")
    return cast(list[object], value)


def _str(value: object, what: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{what} precisa ser um texto não vazio")
    return value


def _int(value: object, what: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"{what} precisa ser um inteiro não negativo")
    return value


def _float(value: object, what: str) -> float:
    if not isinstance(value, int | float) or isinstance(value, bool) or value < 0:
        raise ValueError(f"{what} precisa ser um número não negativo")
    return float(value)


def _sha(value: object, what: str) -> str:
    text = _str(value, what)
    if not _SHA256.match(text):
        raise ValueError(f"{what} precisa ser um SHA-256 em hexadecimal minúsculo")
    return text
