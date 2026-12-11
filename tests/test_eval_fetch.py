import errno
import hashlib
import http.client
import io
import lzma
import os
import tarfile
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from be_my_ears import download as dl
from be_my_ears.download import RemoteFile
from be_my_ears.eval import fetch


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def files(directory: Path) -> list[str]:
    """Arquivos do diretório, sem as travas (que ficam para as próximas rodadas)."""
    return sorted(p.name for p in directory.iterdir() if not p.name.endswith(dl.LOCK_SUFFIX))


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
    with pytest.raises(dl.FetchError, match="SHA-256"):
        fetch.extract_tar_members(archive, {"a.mid": (dest, sha(b"outro"))})
    assert not dest.exists()


def test_extract_reports_missing_member(tmp_path: Path) -> None:
    archive = tmp_path / "a.tar.gz"
    archive.write_bytes(make_tar({"a.mid": b"aaa"}))
    with pytest.raises(dl.FetchError, match="ausentes"):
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

    monkeypatch.setattr(dl.urllib.request, "urlopen", fake_urlopen)
    remote = RemoteFile(tuple(served), sha(payload), len(payload), "MIT")
    dest = tmp_path / "f"
    assert dl.download(remote, dest, log=False) == dest
    assert dest.read_bytes() == payload
    assert calls == ["http://mirror-1/f", "http://mirror-2/f"]
    # Já verificado: não baixa de novo.
    dl.download(remote, dest, log=False)
    assert len(calls) == 2


def test_download_falls_back_on_truncated_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = b"ok"

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        if request.full_url == "http://broken/f":
            raise http.client.IncompleteRead(b"o", 1)
        return FakeResponse(payload)

    monkeypatch.setattr(dl.urllib.request, "urlopen", fake_urlopen)
    remote = RemoteFile(("http://broken/f", "http://ok/f"), sha(payload), 2, "MIT")
    dest = tmp_path / "f"
    dl.download(remote, dest, log=False)
    assert dest.read_bytes() == payload
    assert files(tmp_path) == ["f"]


def test_download_fails_when_no_mirror_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dl.urllib.request, "urlopen", lambda request, timeout: FakeResponse(b"x"))
    remote = RemoteFile(("https://mirror/f",), sha(b"y"), 1, "MIT")
    with pytest.raises(dl.FetchError):
        dl.download(remote, tmp_path / "f", log=False)
    assert files(tmp_path) == []


def test_download_stops_when_response_is_larger_than_expected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = b"ok"
    served = {"http://big/f": payload + b"x" * (3 * dl.CHUNK), "http://ok/f": payload}
    reads: list[int] = []

    class CountingResponse(FakeResponse):
        def read(self, size: int | None = -1) -> bytes:
            chunk = super().read(size)
            reads.append(len(chunk))
            return chunk

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        return CountingResponse(served[request.full_url])

    monkeypatch.setattr(dl.urllib.request, "urlopen", fake_urlopen)
    remote = RemoteFile(tuple(served), sha(payload), len(payload), "MIT")
    dest = tmp_path / "f"
    dl.download(remote, dest, log=False)
    assert dest.read_bytes() == payload
    assert files(tmp_path) == ["f"]
    # O espelho grande parou no primeiro bloco, sem baixar o resto.
    assert reads[0] == dl.CHUNK and reads[1] == len(payload)


def test_download_reports_oversized_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dl.urllib.request, "urlopen", lambda request, timeout: FakeResponse(b"xyz"))
    remote = RemoteFile(("https://mirror/f",), sha(b"xy"), 2, "MIT")
    with pytest.raises(dl.FetchError, match="maior que"):
        dl.download(remote, tmp_path / "f", log=False)
    assert files(tmp_path) == []


def test_download_rejects_other_schemes(tmp_path: Path) -> None:
    remote = RemoteFile(("file:///etc/passwd",), sha(b"y"), 1, "MIT")
    with pytest.raises(dl.FetchError, match="esquema"):
        dl.download(remote, tmp_path / "f", log=False)


def test_download_waits_for_another_run_and_reuses_its_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Duas rodadas no mesmo cache: a segunda espera a trava e não baixa de novo."""
    payload = b"pesos"
    calls: list[str] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> FakeResponse:
        calls.append(request.full_url)
        return FakeResponse(payload)

    monkeypatch.setattr(dl.urllib.request, "urlopen", fake_urlopen)
    remote = RemoteFile(("https://mirror/f",), sha(payload), len(payload), "MIT")
    dest = tmp_path / "f"
    done: list[Path] = []
    with dl.file_lock(dest, log=False):  # a "outra rodada", baixando
        waiting = threading.Thread(target=lambda: done.append(dl.download(remote, dest)))
        waiting.start()
        deadline = time.monotonic() + 5
        while "esperando" not in capsys.readouterr().out:
            assert time.monotonic() < deadline, "a segunda rodada não esperou a trava"
            time.sleep(0.01)
        assert not done
        dest.write_bytes(payload)  # a outra rodada termina o download
    waiting.join(timeout=5)
    assert done == [dest]
    assert calls == []
    assert files(tmp_path) == ["f"]


def test_file_lock_is_released_after_an_error(tmp_path: Path) -> None:
    target = tmp_path / "x"
    with pytest.raises(RuntimeError), dl.file_lock(target, log=False):
        raise RuntimeError("falhou")
    with dl.file_lock(target, log=False):  # não fica presa
        pass


@pytest.mark.skipif(os.geteuid() == 0, reason="root grava em pasta só de leitura")
def test_file_lock_skips_a_read_only_cache(tmp_path: Path) -> None:
    """Num cache completo mas só de leitura, a rodada segue sem a trava em vez de falhar."""
    cache = tmp_path / "cache"
    cache.mkdir()
    cache.chmod(0o500)
    try:
        with dl.file_lock(cache / "rendered", log=False):
            pass
        assert list(cache.iterdir()) == []
    finally:
        cache.chmod(0o700)


@pytest.mark.skipif(os.geteuid() == 0, reason="root grava em arquivo só de leitura")
def test_file_lock_fails_when_the_lock_cannot_be_created_in_a_writable_cache(
    tmp_path: Path,
) -> None:
    """Trava de outro usuário numa pasta gravável: erro claro, não proteção desligada."""
    lock = tmp_path / ("f" + dl.LOCK_SUFFIX)
    lock.touch()
    lock.chmod(0o400)
    try:
        with pytest.raises(dl.CacheLockError, match="trava"), dl.file_lock(tmp_path / "f"):
            pass
    finally:
        lock.chmod(0o600)


def test_file_lock_runs_without_lock_when_flock_is_unsupported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_flock(fd: object, operation: int) -> None:
        raise OSError(errno.ENOLCK, "sem suporte a trava")

    monkeypatch.setattr(dl.fcntl, "flock", no_flock)
    ran: list[bool] = []
    with dl.file_lock(tmp_path / "f", log=False):
        ran.append(True)
    assert ran == [True]


def test_download_reports_a_folder_it_cannot_create(tmp_path: Path) -> None:
    blocker = tmp_path / "arquivo"
    blocker.write_bytes(b"")
    remote = RemoteFile(("https://mirror/f",), sha(b"y"), 1, "MIT")
    with pytest.raises(OSError) as info:
        dl.download(remote, blocker / "sub" / "f", log=False)
    assert not isinstance(info.value, dl.FetchError)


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
    with pytest.raises(dl.FetchError, match="cabeçalho"):
        fetch.deb_data_tar(deb)
