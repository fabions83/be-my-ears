"""Download de arquivos fixados por SHA-256 (dados do eval e pesos de modelos).

Nada baixado é versionado: os destinos ficam em `data/cache/` (ignorado pelo git). O arquivo
só é usado depois de conferido; um download parcial nunca fica no lugar do destino.

O cache é compartilhado entre rodadas (ex.: dois `eval-runner`s no mesmo checkout). Cada
download segura uma trava de arquivo (`file_lock`) no destino, para que duas rodadas não gravem
no mesmo `.part` ao mesmo tempo: a segunda espera e encontra o arquivo pronto.
"""

from __future__ import annotations

import errno
import fcntl
import hashlib
import http.client
import os
import urllib.request
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, TextIO

CHUNK = 1 << 20
USER_AGENT = "be-my-ears"


@dataclass(frozen=True)
class RemoteFile:
    """Arquivo baixado da internet, verificado por SHA-256 antes de ser usado."""

    urls: tuple[str, ...]
    sha256: str
    size: int
    license: str


class FetchError(RuntimeError):
    pass


class TooLarge(FetchError):
    """O servidor mandou mais bytes do que o tamanho fixado."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_verified(path: Path, sha256: str) -> bool:
    return path.is_file() and sha256_file(path) == sha256


# Sufixo dos arquivos de trava (ignorados pelo git, como os `.part`).
LOCK_SUFFIX = ".bme-lock"


class CacheLockError(FetchError):
    """Não deu para criar a trava numa pasta de cache em que dá para gravar."""


@contextmanager
def file_lock(target: Path, *, log: bool = True) -> Generator[None]:
    """Trava exclusiva entre processos para `target`, num arquivo `<target><LOCK_SUFFIX>`.

    É uma trava do sistema (`flock`): o sistema a solta se o processo morrer, então não sobra
    trava presa depois de uma rodada interrompida. Se outra rodada estiver com ela, espera.

    Segue sem a trava em dois casos, em que ela não protege nada ou não existe: a pasta é só de
    leitura (ex.: cache completo de outro usuário; quem precisar gravar falha no próprio
    arquivo) ou o sistema de arquivos não suporta `flock` (ex.: alguns NFS e FUSE). Numa pasta
    em que dá para gravar, falhar ao criar a trava é erro (`CacheLockError`), e não um
    desligamento silencioso da proteção.
    """
    handle = _open_lock(target)
    if handle is None:
        yield
        return
    with handle:
        if not _acquire(handle, target, log=log):
            yield
            return
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _open_lock(target: Path) -> TextIO | None:
    lock_path = target.with_name(target.name + LOCK_SUFFIX)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        return lock_path.open("a")
    except OSError as exc:
        if target.parent.is_dir() and os.access(target.parent, os.W_OK):
            raise CacheLockError(f"falha ao criar a trava {lock_path}: {exc}") from exc
        return None  # pasta só de leitura


def _acquire(handle: TextIO, target: Path, *, log: bool) -> bool:
    """Pega a trava, esperando se preciso; `False` se o sistema de arquivos não tem `flock`."""
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        if log:
            print(f"esperando outra rodada liberar {target}…", flush=True)
        fcntl.flock(handle, fcntl.LOCK_EX)
    except OSError as exc:
        if exc.errno not in _NO_LOCK_SUPPORT:
            raise
        return False
    return True


# `flock` sem suporte no sistema de arquivos.
_NO_LOCK_SUPPORT = {errno.ENOLCK, errno.EOPNOTSUPP, errno.ENOTSUP, errno.EINVAL}


def download(remote: RemoteFile, dest: Path, *, log: bool = True) -> Path:
    """Baixa `remote` para `dest` (se ainda não estiver lá) e confere o SHA-256."""
    if is_verified(dest, remote.sha256):
        return dest
    with file_lock(dest, log=log):
        # Outra rodada pode ter baixado enquanto esta esperava a trava.
        if is_verified(dest, remote.sha256):
            return dest
        return _download_locked(remote, dest, log=log)


def _download_locked(remote: RemoteFile, dest: Path, *, log: bool) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".part")
    errors: list[str] = []
    for url in remote.urls:
        if not url.startswith(("https://", "http://")):
            errors.append(f"{url}: esquema não permitido")
            continue
        if log:
            print(f"baixando {url} ({remote.size / 1e6:.0f} MB)…", flush=True)
        try:
            digest = _stream_to(url, partial, max_bytes=remote.size)
        except (OSError, http.client.HTTPException, TooLarge) as exc:
            errors.append(f"{url}: {exc!r}")
            partial.unlink(missing_ok=True)
            continue
        if digest != remote.sha256:
            errors.append(f"{url}: SHA-256 {digest}, esperado {remote.sha256}")
            partial.unlink(missing_ok=True)
            continue
        partial.replace(dest)
        return dest
    raise FetchError("falha ao baixar " + dest.name + ":\n  " + "\n  ".join(errors))


def _stream_to(url: str, path: Path, *, max_bytes: int) -> str:
    """Grava a resposta em `path` e devolve o SHA-256; para se passar de `max_bytes`."""
    digest = hashlib.sha256()
    total = 0
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response, path.open("wb") as out:
        stream: BinaryIO = response
        while chunk := stream.read(CHUNK):
            total += len(chunk)
            if total > max_bytes:
                raise TooLarge(f"resposta maior que os {max_bytes} bytes esperados")
            digest.update(chunk)
            out.write(chunk)
    return digest.hexdigest()
