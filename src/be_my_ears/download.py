"""Download de arquivos fixados por SHA-256 (dados do eval e pesos de modelos).

Nada baixado é versionado: os destinos ficam em `data/cache/` (ignorado pelo git). O arquivo
só é usado depois de conferido; um download parcial nunca fica no lugar do destino.
"""

from __future__ import annotations

import hashlib
import http.client
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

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


def download(remote: RemoteFile, dest: Path, *, log: bool = True) -> Path:
    """Baixa `remote` para `dest` (se ainda não estiver lá) e confere o SHA-256."""
    if is_verified(dest, remote.sha256):
        return dest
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
