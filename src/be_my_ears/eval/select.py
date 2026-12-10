"""Seleção dos trechos do manifesto a partir do pacote `clean_midi` do Lakh MIDI Dataset.

Ferramenta de manutenção: roda uma vez, e o resultado vai fixado no `manifest.json`. A seleção
é determinística (ordem pelo SHA-256 do arquivo, sem sorteio), então rodar de novo com o mesmo
pacote e as mesmas regras gera a mesma lista.

Regras:
- O MIDI precisa ter bateria, baixo, guitarra, uma faixa de voz/melodia e uma faixa de teclado
  (piano, órgão ou synth lead/pad) que não pareça ser a voz.
- Janela de 30 s com início múltiplo de 5 s, com o máximo de notas do teclado, desde que o
  teclado tenha `MIN_KEYBOARD_ONSETS` notas depois do corte (as que entram no gabarito) e cada
  parte da banda tenha `MIN_BAND_ONSETS` onsets.
- O teclado não pode dobrar a voz (mesmo pitch ou oitava, ±50 ms) em mais da metade das notas
  da voz: o eval mediria a voz substituta, não o teclado.
- Volume (CC 7) e expressão (CC 11) do teclado na janela não podem ficar abaixo de 20 (um
  "reset all controllers", CC 121, volta a expressão ao máximo, como no corte).
- No máximo um trecho por artista; cotas iguais por timbre (synth: 4 leads e 3 pads).
"""

from __future__ import annotations

import hashlib
import io
import tarfile
import warnings
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import pretty_midi

from be_my_ears.eval import gm
from be_my_ears.eval.excerpt import END_GUARD, RESET_ALL_CONTROLLERS, cut_notes
from be_my_ears.eval.gm import Timbre

WINDOW_STEP = 5.0
MIN_KEYBOARD_ONSETS = 40
MIN_BAND_ONSETS = 5
MAX_VOICE_DOUBLING = 0.5
MIN_CONTROLLER_LEVEL = 20
QUOTA_PER_TIMBRE = 7
SYNTH_LEAD_QUOTA = 4


@dataclass(frozen=True)
class Candidate:
    timbre: Timbre
    is_pad: bool
    source: str
    sha256: str
    keyboard_track: int
    voice_track: int
    band_tracks: tuple[int, ...]
    start: float
    keyboard_onsets: int


def _onsets(track: pretty_midi.Instrument, start: float, stop: float) -> list[tuple[float, int]]:
    return [(n.start, n.pitch) for n in track.notes if start <= n.start < stop]


def _doubling(keys: Sequence[tuple[float, int]], voice: Sequence[tuple[float, int]]) -> float:
    if not voice:
        return 0.0
    doubled = sum(
        1
        for vt, vp in voice
        if any(abs(kt - vt) <= 0.05 and (kp - vp) % 12 == 0 for kt, kp in keys)
    )
    return doubled / len(voice)


def _controllers_ok(track: pretty_midi.Instrument, start: float, stop: float) -> bool:
    last: dict[int, int] = {}
    for cc in sorted(track.control_changes, key=lambda c: c.time):
        if cc.number == RESET_ALL_CONTROLLERS and cc.time <= start:
            last.pop(11, None)  # o reset volta a expressão ao máximo; o volume fica
            continue
        if cc.number not in (7, 11):
            continue
        if cc.time <= start:
            last[cc.number] = cc.value
        elif cc.time < stop and cc.value < MIN_CONTROLLER_LEVEL:
            return False
    return all(v >= MIN_CONTROLLER_LEVEL for v in last.values())


def candidates_in(
    midi: pretty_midi.PrettyMIDI, *, source: str, sha256: str, duration: float
) -> list[Candidate]:
    """Todas as opções (teclado + janela) válidas de um MIDI, a melhor janela por faixa."""
    tracks = midi.instruments
    drums = [i for i, t in enumerate(tracks) if t.is_drum and t.notes]
    bass = [i for i, t in enumerate(tracks) if gm.is_bass(t.program, t.is_drum) and t.notes]
    guitar = [i for i, t in enumerate(tracks) if gm.is_guitar(t.program, t.is_drum) and t.notes]
    voices = [i for i, t in enumerate(tracks) if gm.looks_like_voice(t.program, t.is_drum, t.name)]
    band_set = {*drums, *bass, *guitar}
    voices = [i for i in voices if tracks[i].notes and i not in band_set]
    if not (drums and bass and guitar and voices):
        return []
    voice = max(voices, key=lambda i: (len(tracks[i].notes), -i))
    band = tuple(sorted(band_set))
    end_time = midi.get_end_time()

    found: list[Candidate] = []
    for k, track in enumerate(tracks):
        timbre = gm.keyboard_timbre(track.program, track.is_drum)
        if timbre is None or k == voice or k in band:
            continue
        if gm.looks_like_voice(track.program, track.is_drum, track.name):
            continue
        best: Candidate | None = None
        start = 0.0
        while start + duration <= end_time:
            stop = start + duration - END_GUARD
            keys = _onsets(track, start, stop)
            kept = len(cut_notes(track.notes, start, duration))
            groups = [drums, bass, guitar, [voice]]
            band_ok = all(
                sum(len(_onsets(tracks[i], start, stop)) for i in group) >= MIN_BAND_ONSETS
                for group in groups
            )
            if (
                kept >= MIN_KEYBOARD_ONSETS
                and band_ok
                and (best is None or kept > best.keyboard_onsets)
                and _doubling(keys, _onsets(tracks[voice], start, stop)) <= MAX_VOICE_DOUBLING
                and _controllers_ok(track, start, start + duration)
            ):
                best = Candidate(
                    timbre=timbre,
                    is_pad=track.program in gm.SYNTH_PAD_PROGRAMS,
                    source=source,
                    sha256=sha256,
                    keyboard_track=k,
                    voice_track=voice,
                    band_tracks=band,
                    start=start,
                    keyboard_onsets=kept,
                )
            start += WINDOW_STEP
        if best is not None:
            found.append(best)
    return found


def iter_archive_midis(archive: Path) -> Iterator[tuple[str, bytes]]:
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            if not member.isfile() or not member.name.lower().endswith((".mid", ".midi")):
                continue
            f = tar.extractfile(member)
            if f is not None:
                yield member.name, f.read()


def _artist(source: str) -> str:
    parts = source.split("/")
    return parts[-2] if len(parts) >= 2 else source


def select(archive: Path, *, duration: float, log: bool = True) -> list[Candidate]:
    """Percorre o pacote na ordem do SHA-256 e preenche as cotas por timbre."""
    files = sorted(
        (hashlib.sha256(data).hexdigest(), name, data) for name, data in iter_archive_midis(archive)
    )
    if log:
        print(f"{len(files)} MIDIs no pacote", flush=True)
    chosen: list[Candidate] = []
    artists: set[str] = set()
    seen: set[str] = set()

    def need(c: Candidate) -> bool:
        same = [x for x in chosen if x.timbre == c.timbre]
        if len(same) >= QUOTA_PER_TIMBRE:
            return False
        if c.timbre != Timbre.SYNTH:
            return True
        pads = sum(1 for x in same if x.is_pad)
        leads = len(same) - pads
        return pads < QUOTA_PER_TIMBRE - SYNTH_LEAD_QUOTA if c.is_pad else leads < SYNTH_LEAD_QUOTA

    for sha256, name, data in files:
        if len(chosen) == QUOTA_PER_TIMBRE * len(Timbre):
            break
        if sha256 in seen or _artist(name) in artists:
            continue
        seen.add(sha256)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                midi = pretty_midi.PrettyMIDI(io.BytesIO(data))
        except Exception:  # MIDIs quebrados existem no Lakh; só pulamos.
            continue
        options = [c for c in candidates_in(midi, source=name, sha256=sha256, duration=duration)]
        options = [c for c in options if need(c)]
        if not options:
            continue
        counts = {t: sum(1 for x in chosen if x.timbre == t) for t in Timbre}
        order = list(Timbre)
        pick = min(
            options,
            key=lambda c: (counts[c.timbre], order.index(c.timbre), -c.keyboard_onsets),
        )
        chosen.append(pick)
        artists.add(_artist(name))
        if log:
            print(f"  {pick.timbre.value}: {name} (faixa {pick.keyboard_track})", flush=True)
    return sorted(chosen, key=lambda c: (list(Timbre).index(c.timbre), c.sha256))


def to_manifest_entries(
    candidates: Sequence[Candidate], keyboard_notes: Sequence[int]
) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    counters: dict[Timbre, int] = {}
    for c, notes in zip(candidates, keyboard_notes, strict=True):
        counters[c.timbre] = counters.get(c.timbre, 0) + 1
        entries.append(
            {
                "id": f"{c.timbre.value}-{counters[c.timbre]:02d}",
                "timbre": c.timbre.value,
                "source": c.source,
                "sha256": c.sha256,
                "keyboard_track": c.keyboard_track,
                "voice_track": c.voice_track,
                "band_tracks": list(c.band_tracks),
                "start": c.start,
                "keyboard_notes": notes,
            }
        )
    return entries
