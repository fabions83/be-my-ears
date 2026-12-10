"""Download dos dados do eval, sempre verificado por SHA-256.

Nada daqui é versionado: tudo vai para o diretório de dados (padrão `data/cache/eval/`,
ignorado pelo git). Arquivos de pacotes são lidos membro a membro, sem `extractall`, e gravados
em caminhos escolhidos por nós, nunca pelo nome dentro do pacote.
"""

from __future__ import annotations

import hashlib
import http.client
import io
import lzma
import tarfile
import urllib.request
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import BinaryIO, Literal

from be_my_ears.eval.manifest import Manifest, RemoteFile

CHUNK = 1 << 20
USER_AGENT = "be-my-ears-eval"

Compression = Literal["gz", ""]


class FetchError(RuntimeError):
    pass


class TooLarge(FetchError):
    """O servidor mandou mais bytes do que o tamanho fixado no manifesto."""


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


def extract_tar_members(
    archive: Path | BinaryIO,
    wanted: Mapping[str, tuple[Path, str]],
    *,
    compression: Compression = "gz",
) -> None:
    """Extrai de um tar só os membros pedidos, conferindo o SHA-256 de cada um.

    `wanted` mapeia o nome do membro para (destino, sha256). Destinos já verificados são
    pulados. Membro ausente ou com hash errado é erro.
    """
    pending = {name: target for name, target in wanted.items() if not is_verified(*target)}
    if not pending:
        return
    with _open_tar(archive, compression) as tar:
        for member in tar:
            target = pending.get(member.name)
            if target is None or not member.isfile():
                continue
            source = tar.extractfile(member)
            if source is None:
                continue
            data = source.read()
            dest, sha256 = target
            if sha256_bytes(data) != sha256:
                raise FetchError(f"SHA-256 inesperado para {member.name!r} no pacote")
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".part")
            tmp.write_bytes(data)
            tmp.replace(dest)
            del pending[member.name]
            if not pending:
                return
    raise FetchError(f"membros ausentes no pacote: {sorted(pending)}")


def _open_tar(archive: Path | BinaryIO, compression: Compression) -> tarfile.TarFile:
    if isinstance(archive, Path):
        return tarfile.open(archive, "r:gz") if compression == "gz" else tarfile.open(archive, "r:")
    if compression == "gz":
        return tarfile.open(fileobj=archive, mode="r:gz")
    return tarfile.open(fileobj=archive, mode="r:")


def deb_data_tar(deb: Path) -> tuple[BinaryIO, Compression]:
    """Devolve o `data.tar.*` de um pacote .deb (formato `ar`) e sua compressão para o tarfile."""
    for name, payload in _ar_members(deb.read_bytes()):
        if name.startswith("data.tar"):
            suffix = name.removeprefix("data.tar")
            if suffix == ".xz":
                return io.BytesIO(lzma.decompress(payload)), ""
            if suffix == ".gz":
                return io.BytesIO(payload), "gz"
            if suffix == "":
                return io.BytesIO(payload), ""
            raise FetchError(f"compressão não suportada no .deb: {name}")
    raise FetchError("pacote .deb sem data.tar")


def _ar_members(blob: bytes) -> Iterator[tuple[str, bytes]]:
    if not blob.startswith(b"!<arch>\n"):
        raise FetchError("arquivo não é um pacote ar/.deb")
    pos = 8
    while pos + 60 <= len(blob):
        header = blob[pos : pos + 60]
        try:
            name = header[:16].decode("ascii").strip().rstrip("/")
            size = int(header[48:58].decode("ascii").strip())
        except ValueError as exc:  # UnicodeDecodeError também é ValueError
            raise FetchError(f"cabeçalho ar inválido na posição {pos}") from exc
        start = pos + 60
        yield name, blob[start : start + size]
        pos = start + size + (size % 2)


def midi_path(data_dir: Path, sha256: str) -> Path:
    return data_dir / "midi" / f"{sha256}.mid"


def soundfont_path(data_dir: Path, manifest: Manifest) -> Path:
    return data_dir / "soundfont" / f"{manifest.soundfont.member_sha256[:16]}.sf2"


def fetch_all(manifest: Manifest, data_dir: Path) -> None:
    """Garante no `data_dir` os MIDIs dos trechos e o soundfont, todos verificados."""
    downloads = data_dir / "downloads"
    wanted = {e.source: (midi_path(data_dir, e.sha256), e.sha256) for e in manifest.excerpts}
    if not all(is_verified(*t) for t in wanted.values()):
        archive = download(manifest.midi_archive, downloads / "midi-archive.tar.gz")
        extract_tar_members(archive, wanted)

    sf = manifest.soundfont
    sf_dest = soundfont_path(data_dir, manifest)
    if not is_verified(sf_dest, sf.member_sha256):
        deb = download(sf.package, downloads / "soundfont.deb")
        data_tar, compression = deb_data_tar(deb)
        extract_tar_members(
            data_tar, {sf.member: (sf_dest, sf.member_sha256)}, compression=compression
        )
