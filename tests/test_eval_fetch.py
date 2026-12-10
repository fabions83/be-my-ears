import hashlib
import http.client
import io
import lzma
import tarfile
import urllib.request
from pathlib import Path

import pytest

from be_my_ears.eval import fetch
from be_my_ears.eval.manifest import RemoteFile


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_tar(members: dict[str, bytes], compression: str = "gz") -> bytes:
    buf = io.BytesIO()
    mode = "w:gz" if compression == "gz" else "w"
    with tarfile.open(fileobj=buf, mode=mode) as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_extracts_only_wanted_members_to_our_paths(tmp_path: Path) -> None:
    archive = tmp_path / "a.tar.gz"
    archive.write_bytes(make_tar({"x/a.mid": b"aaa", "../evil.mid": b"evil", "b.mid": b"bbb"}))
    dest = tmp_path / "out" / "a.mid"
    fetch.extract_tar_members(archive, {"x/a.mid": (dest, sha(b"aaa"))})
    assert dest.read_bytes() == b"aaa"
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["a.mid"]
    assert not (tmp_path / "evil.mid").exists()


def test_extract_rejects_wrong_hash(tmp_path: Path) -> None:
    archive = tmp_path / "a.tar.gz"
    archive.write_bytes(make_tar({"a.mid": b"aaa"}))
    dest = tmp_path / "a.mid"
    with pytest.raises(fetch.FetchError, match="SHA-256"):
        fetch.extract_tar_members(archive, {"a.mid": (dest, sha(b"outro"))})
    assert not dest.exists()


def test_extract_reports_missing_member(tmp_path: Path) -> None:
    archive = tmp_path / "a.tar.gz"
    archive.write_bytes(make_tar({"a.mid": b"aaa"}))
    with pytest.raises(fetch.FetchError, match="ausentes"):
        fetch.extract_tar_members(archive, {"b.mid": (tmp_path / "b.mid", sha(b"bbb"))})


class FakeResponse(io.BytesIO):
    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def test_download_verifies_hash_and_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = b"conteudo certo"
    served = {"http://mirror-1/f": b"adulterado", "http://mirror-2/f": payload}
    calls: list[str] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        url = request.full_url
        calls.append(url)
        return FakeResponse(served[url])

    monkeypatch.setattr(fetch.urllib.request, "urlopen", fake_urlopen)
    remote = RemoteFile(tuple(served), sha(payload), len(payload), "MIT")
    dest = tmp_path / "f"
    assert fetch.download(remote, dest, log=False) == dest
    assert dest.read_bytes() == payload
    assert calls == ["http://mirror-1/f", "http://mirror-2/f"]
    # Já verificado: não baixa de novo.
    fetch.download(remote, dest, log=False)
    assert len(calls) == 2


def test_download_falls_back_on_truncated_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = b"ok"

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        if request.full_url == "http://broken/f":
            raise http.client.IncompleteRead(b"o", 1)
        return FakeResponse(payload)

    monkeypatch.setattr(fetch.urllib.request, "urlopen", fake_urlopen)
    remote = RemoteFile(("http://broken/f", "http://ok/f"), sha(payload), 2, "MIT")
    dest = tmp_path / "f"
    fetch.download(remote, dest, log=False)
    assert dest.read_bytes() == payload
    assert sorted(p.name for p in tmp_path.iterdir()) == ["f"]


def test_download_fails_when_no_mirror_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        fetch.urllib.request, "urlopen", lambda request, timeout: FakeResponse(b"x")
    )
    remote = RemoteFile(("https://mirror/f",), sha(b"y"), 1, "MIT")
    with pytest.raises(fetch.FetchError):
        fetch.download(remote, tmp_path / "f", log=False)
    assert list(tmp_path.iterdir()) == []


def test_download_stops_when_response_is_larger_than_expected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = b"ok"
    served = {"http://big/f": payload + b"x" * (3 * fetch.CHUNK), "http://ok/f": payload}
    reads: list[int] = []

    class CountingResponse(FakeResponse):
        def read(self, size: int | None = -1) -> bytes:
            chunk = super().read(size)
            reads.append(len(chunk))
            return chunk

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        return CountingResponse(served[request.full_url])

    monkeypatch.setattr(fetch.urllib.request, "urlopen", fake_urlopen)
    remote = RemoteFile(tuple(served), sha(payload), len(payload), "MIT")
    dest = tmp_path / "f"
    fetch.download(remote, dest, log=False)
    assert dest.read_bytes() == payload
    assert sorted(p.name for p in tmp_path.iterdir()) == ["f"]
    # O espelho grande parou no primeiro bloco, sem baixar o resto.
    assert reads[0] == fetch.CHUNK and reads[1] == len(payload)


def test_download_reports_oversized_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        fetch.urllib.request, "urlopen", lambda request, timeout: FakeResponse(b"xyz")
    )
    remote = RemoteFile(("https://mirror/f",), sha(b"xy"), 2, "MIT")
    with pytest.raises(fetch.FetchError, match="maior que"):
        fetch.download(remote, tmp_path / "f", log=False)
    assert list(tmp_path.iterdir()) == []


def test_download_rejects_other_schemes(tmp_path: Path) -> None:
    remote = RemoteFile(("file:///etc/passwd",), sha(b"y"), 1, "MIT")
    with pytest.raises(fetch.FetchError, match="esquema"):
        fetch.download(remote, tmp_path / "f", log=False)


def ar_archive(members: dict[str, bytes]) -> bytes:
    out = bytearray(b"!<arch>\n")
    for name, data in members.items():
        header = f"{name + '/':<16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(data):<10}`\n"
        out += header.encode("ascii") + data + (b"\n" if len(data) % 2 else b"")
    return bytes(out)


def test_deb_data_tar_xz(tmp_path: Path) -> None:
    sf2 = b"soundfont" * 10
    data_tar = lzma.compress(make_tar({"./usr/share/sounds/sf2/X.sf2": sf2}, compression=""))
    deb = tmp_path / "x.deb"
    deb.write_bytes(ar_archive({"debian-binary": b"2.0\n", "data.tar.xz": data_tar}))
    stream, compression = fetch.deb_data_tar(deb)
    dest = tmp_path / "X.sf2"
    fetch.extract_tar_members(
        stream, {"./usr/share/sounds/sf2/X.sf2": (dest, sha(sf2))}, compression=compression
    )
    assert dest.read_bytes() == sf2


def test_deb_with_bad_ar_header(tmp_path: Path) -> None:
    deb = tmp_path / "x.deb"
    deb.write_bytes(b"!<arch>\n" + b"data.tar.xz/    " + b"x" * 32 + b"tamanho!!!" + b"`\n")
    with pytest.raises(fetch.FetchError, match="cabeçalho"):
        fetch.deb_data_tar(deb)
