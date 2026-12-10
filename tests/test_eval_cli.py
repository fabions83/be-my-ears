import hashlib
import io
import tarfile
from pathlib import Path

import pytest
from eval_helpers import synthetic_song

from be_my_ears.eval import cli


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def midi_bytes(seed: int, tmp_path: Path) -> bytes:
    path = tmp_path / f"{seed}.mid"
    synthetic_song(seed, seconds=2.0).write(path)
    return path.read_bytes()


def archive(tmp_path: Path, members: dict[str, bytes]) -> Path:
    path = tmp_path / "clean_midi.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return path


def test_load_from_archive_reads_only_requested_members(tmp_path: Path) -> None:
    members = {f"Artist {i}/Song.mid": midi_bytes(i, tmp_path) for i in range(3)}
    wanted = {name: sha(members[name]) for name in ("Artist 0/Song.mid", "Artist 2/Song.mid")}
    loaded = cli._load_from_archive(archive(tmp_path, members), wanted)  # pyright: ignore[reportPrivateUsage]
    assert sorted(loaded) == sorted(wanted.values())
    assert all(len(m.instruments) == 6 for m in loaded.values())


def test_load_from_archive_matches_the_hash_not_only_the_name(tmp_path: Path) -> None:
    first, second = midi_bytes(1, tmp_path), midi_bytes(2, tmp_path)
    path = tmp_path / "dup.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        for data in (first, second):  # o mesmo nome duas vezes, com conteúdos diferentes
            info = tarfile.TarInfo("A/x.mid")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    loaded = cli._load_from_archive(path, {"A/x.mid": sha(first)})  # pyright: ignore[reportPrivateUsage]
    assert list(loaded) == [sha(first)]


def test_load_from_archive_reports_missing_member(tmp_path: Path) -> None:
    data = midi_bytes(1, tmp_path)
    path = archive(tmp_path, {"A/x.mid": data})
    with pytest.raises(ValueError, match="ausentes"):
        cli._load_from_archive(path, {"A/x.mid": sha(data), "B/y.mid": "0" * 64})  # pyright: ignore[reportPrivateUsage]
