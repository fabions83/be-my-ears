"""Download dos dados do eval, sempre verificado por SHA-256 (`be_my_ears.download`).

Nada daqui é versionado: tudo vai para o diretório de dados (padrão `data/cache/eval/`,
ignorado pelo git). Arquivos de pacotes são lidos membro a membro, sem `extractall`, e gravados
em caminhos escolhidos por nós, nunca pelo nome dentro do pacote.
"""

from __future__ import annotations

import io
import lzma
import tarfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import BinaryIO, Literal

from be_my_ears.download import FetchError, download, file_lock, is_verified, sha256_bytes
from be_my_ears.eval.manifest import Manifest

Compression = Literal["gz", ""]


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


def fetch_all(manifest: Manifest, data_dir: Path, *, log: bool = True) -> None:
    """Garante no `data_dir` os MIDIs dos trechos e o soundfont, todos verificados.

    Segura uma trava no `data_dir` enquanto extrai, para que duas rodadas no mesmo cache não
    gravem no mesmo `.part` ao mesmo tempo.
    """
    with file_lock(data_dir / "fetch", log=log):
        _fetch_all_locked(manifest, data_dir, log=log)


def _fetch_all_locked(manifest: Manifest, data_dir: Path, *, log: bool) -> None:
    downloads = data_dir / "downloads"
    wanted = {e.source: (midi_path(data_dir, e.sha256), e.sha256) for e in manifest.excerpts}
    if not all(is_verified(*t) for t in wanted.values()):
        archive = download(manifest.midi_archive, downloads / "midi-archive.tar.gz", log=log)
        extract_tar_members(archive, wanted)

    sf = manifest.soundfont
    sf_dest = soundfont_path(data_dir, manifest)
    if not is_verified(sf_dest, sf.member_sha256):
        deb = download(sf.package, downloads / "soundfont.deb", log=log)
        data_tar, compression = deb_data_tar(deb)
        extract_tar_members(
            data_tar, {sf.member: (sf_dest, sf.member_sha256)}, compression=compression
        )
