"""Modelos de áudio: dependências opcionais e pesos fixados por SHA-256 (SPEC §4, ADR-0012).

As bibliotecas dos modelos (PyTorch, Demucs, Basic Pitch, ByteDance) ficam no extra `models`
(`uv sync --extra models`), fora da instalação padrão: o CI não as instala nem baixa pesos.
Elas são importadas só na hora do uso, por `require`, e o que sai delas é convertido logo para
tipos nossos (`Note`, arrays do numpy).

Os pesos são baixados uma vez para o diretório de modelos (no eval, `data/cache/models/`, ao
lado do `--data-dir`; ignorado pelo git) e conferidos por SHA-256 antes de cada carga. Os pesos
do Basic Pitch vêm dentro do próprio pacote, fixado pelo `uv.lock`.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from be_my_ears.download import RemoteFile, download


class MissingModelDependency(RuntimeError):
    """Uma biblioteca de modelo não está instalada."""


def require(module: str) -> ModuleType:
    """Importa uma biblioteca do extra `models`, com uma mensagem clara se faltar."""
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        raise MissingModelDependency(
            f"falha ao importar {module} ({exc}); as bibliotecas de modelos vêm com "
            "`uv sync --extra models` (ADR-0012)"
        ) from exc


@dataclass(frozen=True)
class Weights:
    """Pesos de um modelo: onde baixar, o SHA-256 e o nome do arquivo no diretório de modelos."""

    filename: str
    remote: RemoteFile


# Demucs v4 (Hybrid Transformer), pesos oficiais do repositório legado do Demucs. O nome do
# arquivo segue o formato do Demucs, `<assinatura>-<8 primeiros dígitos do SHA-256>`; quem confere
# o hash é o `fetch_weights` (o `load_model` do Demucs não olha o nome).
HTDEMUCS = Weights(
    "demucs/955717e8-8726e21a.th",
    RemoteFile(
        urls=("https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/955717e8-8726e21a.th",),
        sha256="8726e21a993978c7ba086d3872e7608d7d5bfca646ca4aca459ffda844faa8b4",
        size=84141911,
        license="MIT (Demucs, Meta)",
    ),
)
HTDEMUCS_6S = Weights(
    "demucs/5c90dfd2-34c22ccb.th",
    RemoteFile(
        urls=("https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/5c90dfd2-34c22ccb.th",),
        sha256="34c22ccb381c6f9fdbf324f04e1e2fe21aaaf293f5ded163a162697ff9a02ddd",
        size=54996327,
        license="MIT (Demucs, Meta)",
    ),
)
# Checkpoint "Note_pedal" do piano_transcription (Kong et al., 2021), publicado no Zenodo
# (registro 4034264). É o mesmo arquivo que o `piano_transcription_inference` baixaria sozinho,
# mas sem conferir o hash.
BYTEDANCE_PIANO = Weights(
    "bytedance/CRNN_note_F1=0.9677_pedal_F1=0.9186.pth",
    RemoteFile(
        urls=(
            "https://zenodo.org/api/records/4034264/files/"
            "CRNN_note_F1=0.9677_pedal_F1=0.9186.pth/content",
        ),
        sha256="c3fa9730725bf4a762f1c14bc80cd5986eacda01b026f5a4a2525cd607876141",
        size=171966578,
        license="CC-BY-4.0 (Qiuqiang Kong et al., ByteDance)",
    ),
)


def fetch_weights(weights: Weights, models_dir: Path) -> Path:
    """Garante os pesos em `models_dir`, conferidos por SHA-256, e devolve o caminho."""
    return download(weights.remote, models_dir / weights.filename)
