import json
from collections import Counter

import pytest

from be_my_ears.eval.gm import Timbre
from be_my_ears.eval.manifest import load_manifest, parse_manifest


def test_versioned_manifest_is_balanced_and_pinned() -> None:
    m = load_manifest()
    assert m.excerpt_seconds == 30.0
    assert Counter(e.timbre for e in m.excerpts) == {t: 7 for t in Timbre}
    assert len({e.sha256 for e in m.excerpts}) == len(m.excerpts)
    artists = [e.source.split("/")[-2] for e in m.excerpts]
    assert len(set(artists)) == len(artists)
    for e in m.excerpts:
        assert e.keyboard_notes > 0
        assert e.keyboard_track not in (e.voice_track, *e.band_tracks)


def minimal() -> dict[str, object]:
    remote = {"urls": ["https://x/y"], "sha256": "a" * 64, "size": 1, "license": "MIT"}
    return {
        "version": 1,
        "excerpt_seconds": 30.0,
        "sources": {
            "midi_archive": remote,
            "soundfont": {"package": remote, "member": "x.sf2", "member_sha256": "b" * 64},
        },
        "excerpts": [],
    }


def test_minimal_manifest_parses() -> None:
    assert parse_manifest(json.dumps(minimal())).excerpts == ()


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("sources", "midi_archive", "sha256"), "nao-e-hash"),
        (("sources", "midi_archive", "urls"), ["file:///etc/passwd"]),
        (("excerpt_seconds",), "30"),
        (("version",), -1),
    ],
)
def test_invalid_manifest(path: tuple[str, ...], value: object) -> None:
    data = minimal()
    target: dict[str, object] = data
    for key in path[:-1]:
        target = target[key]  # type: ignore[assignment]
    target[path[-1]] = value
    with pytest.raises(ValueError):
        parse_manifest(json.dumps(data))


def test_invalid_excerpt_id() -> None:
    data = minimal()
    excerpt = {
        "id": "../fora",
        "timbre": "piano",
        "source": "a/b.mid",
        "sha256": "c" * 64,
        "keyboard_track": 0,
        "voice_track": 1,
        "band_tracks": [2],
        "start": 0.0,
        "keyboard_notes": 1,
    }
    data["excerpts"] = [excerpt]
    with pytest.raises(ValueError, match="id"):
        parse_manifest(json.dumps(data))
