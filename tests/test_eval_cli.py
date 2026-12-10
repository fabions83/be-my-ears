import io
import tarfile
from pathlib import Path

import pytest
from eval_helpers import synthetic_song

from be_my_ears.eval import cli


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
    loaded = cli._load_from_archive(  # pyright: ignore[reportPrivateUsage]
        archive(tmp_path, members), {"Artist 0/Song.mid", "Artist 2/Song.mid"}
    )
    assert sorted(loaded) == ["Artist 0/Song.mid", "Artist 2/Song.mid"]
    assert all(len(m.instruments) == 6 for m in loaded.values())


def test_load_from_archive_reports_missing_member(tmp_path: Path) -> None:
    path = archive(tmp_path, {"A/x.mid": midi_bytes(1, tmp_path)})
    with pytest.raises(ValueError, match="ausentes"):
        cli._load_from_archive(path, {"A/x.mid", "B/y.mid"})  # pyright: ignore[reportPrivateUsage]
