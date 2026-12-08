#!/usr/bin/env python3
"""Posta um aviso curto no #bme-dev do Slack, como o app "be-my-ears agente".

Uso:

    python3 scripts/notify_slack.py "Peguei a BME-7: título. Branch `agent/bme-7-...`"
    echo "texto" | python3 scripts/notify_slack.py

A URL do webhook do app é um segredo: fica no Keychain do macOS (serviço `bme-slack-webhook`,
conta = usuário atual) e nunca é impressa nem versionada. Sem o segredo (ex.: no CI ou fora
do macOS), o script avisa no stderr e sai com 0, para não travar quem chamou. Falha no envio
sai com 1.

Quando avisar está em CLAUDE.md ("Avisos no Slack"). Só usa a biblioteca padrão e roda com o
`python3` do sistema (3.9+).
"""

from __future__ import annotations

import getpass
import json
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence

KEYCHAIN_SERVICE = "bme-slack-webhook"
WEBHOOK_PREFIX = "https://hooks.slack.com/"
MAX_CHARS = 3000
TIMEOUT_SECONDS = 10

# Pontos de injeção para os testes (sem rede e sem Keychain).
Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]
Poster = Callable[[str, bytes], int]


def run_security(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(args), capture_output=True, text=True, timeout=TIMEOUT_SECONDS)


def read_webhook_url(runner: Runner = run_security) -> str | None:
    """Lê a URL do Keychain. Devolve None se não houver segredo válido."""
    cmd = ["security", "find-generic-password", "-a", getpass.getuser()]
    cmd += ["-s", KEYCHAIN_SERVICE, "-w"]
    try:
        result = runner(cmd)
    except (OSError, subprocess.SubprocessError):
        return None  # sem `security` (não é macOS) ou travou
    if result.returncode != 0:
        return None
    url = result.stdout.strip()
    return url if url.startswith(WEBHOOK_PREFIX) else None


def build_payload(text: str) -> bytes:
    payload = {"text": text, "unfurl_links": False, "unfurl_media": False}
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def http_post(url: str, body: bytes) -> int:
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json; charset=utf-8"}
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return int(response.status)


def main(
    argv: Sequence[str],
    *,
    stdin_text: Callable[[], str] = sys.stdin.read,
    runner: Runner = run_security,
    poster: Poster = http_post,
) -> int:
    text = " ".join(argv).strip() if argv else stdin_text().strip()
    if not text:
        print("notify_slack: mensagem vazia; nada enviado.", file=sys.stderr)
        return 2
    if len(text) > MAX_CHARS:
        print(f"notify_slack: mensagem com mais de {MAX_CHARS} caracteres.", file=sys.stderr)
        return 2

    url = read_webhook_url(runner)
    if url is None:
        print(
            f"notify_slack: segredo '{KEYCHAIN_SERVICE}' não encontrado no Keychain; "
            "aviso não enviado.",
            file=sys.stderr,
        )
        return 0

    # As mensagens de erro nunca incluem a URL nem o texto da exceção (que pode citá-la).
    try:
        status = poster(url, build_payload(text))
    except urllib.error.HTTPError as exc:
        print(f"notify_slack: o Slack recusou o aviso (HTTP {exc.code}).", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError) as exc:
        print(f"notify_slack: falha de rede ({type(exc).__name__}).", file=sys.stderr)
        return 1
    if status != 200:
        print(f"notify_slack: resposta inesperada do Slack (HTTP {status}).", file=sys.stderr)
        return 1
    print("notify_slack: aviso enviado.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
