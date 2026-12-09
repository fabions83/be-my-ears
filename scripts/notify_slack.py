#!/usr/bin/env python3
"""Posta um aviso curto no #bme-agentes do Slack, como o app "be-my-ears agente".

Uso (a mensagem vai pelo stdin, num heredoc com o delimitador entre aspas, para que aspas ou
`$(...)` num título de issue nunca sejam interpretados pelo shell):

    python3 scripts/notify_slack.py <<'EOF'
    Peguei a BME-7: título. Branch `agent/bme-7-...`
    EOF

A URL do webhook do app é um segredo: fica no Keychain da máquina local (serviço
`bme-agentes-webhook`, conta = usuário atual) e nunca é impressa nem versionada.

Saída: 0 = enviado, ou o segredo não existe (ex.: no CI, sem o comando `security`; o script só
avisa no stderr, para não travar quem chamou); 1 = falhou (Keychain trancado, rede, Slack
recusou); 2 = uso errado (mensagem vazia ou longa demais).

O texto é escapado (`&`, `<`, `>`) antes do envio: menções como `<!channel>` não disparam.
URLs soltas continuam virando link no Slack.

As regras comuns estão em docs/avisos-slack.md; quando cada agente avisa, na definição dele
(.claude/agents/). Só usa a biblioteca padrão e roda com o `python3` do sistema (3.9+).
"""

from __future__ import annotations

import getpass
import http.client
import json
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence

KEYCHAIN_SERVICE = "bme-agentes-webhook"
KEYCHAIN_NOT_FOUND = 44  # código de saída do `security` quando o item não existe
WEBHOOK_PREFIX = "https://hooks.slack.com/"
MAX_CHARS = 3000
TIMEOUT_SECONDS = 10

# Pontos de injeção para os testes (sem rede e sem Keychain).
Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]
Poster = Callable[[str, bytes], int]


class KeychainError(Exception):
    """O segredo existe (ou deveria existir), mas não deu para lê-lo."""


def run_security(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(args), capture_output=True, text=True, timeout=TIMEOUT_SECONDS, check=False
    )


def read_webhook_url(runner: Runner = run_security) -> str | None:
    """Lê a URL do Keychain. None = segredo não existe; KeychainError = não deu para ler."""
    cmd = ["security", "find-generic-password", "-a", getpass.getuser()]
    cmd += ["-s", KEYCHAIN_SERVICE, "-w"]
    try:
        result = runner(cmd)
    except FileNotFoundError:
        return None  # sem o comando `security` (ex.: no CI)
    except subprocess.TimeoutExpired as exc:
        raise KeychainError("o Keychain não respondeu (trancado?)") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise KeychainError(f"erro ao chamar o Keychain ({type(exc).__name__})") from exc
    if result.returncode == KEYCHAIN_NOT_FOUND:
        return None
    if result.returncode != 0:
        raise KeychainError(f"o Keychain recusou a leitura (código {result.returncode})")
    url = result.stdout.strip()
    if not url.startswith(WEBHOOK_PREFIX):
        raise KeychainError("o valor guardado não é um webhook do Slack")
    return url


def escape_slack(text: str) -> str:
    """Escapa os caracteres de controle do Slack, como a API pede."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_payload(text: str) -> bytes:
    payload = {"text": escape_slack(text), "unfurl_links": False, "unfurl_media": False}
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def http_post(url: str, body: bytes) -> int:
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json; charset=utf-8"}
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return int(response.status)


def read_stdin() -> str | None:
    """Lê a mensagem do stdin; None se o stdin for um terminal (evita travar esperando)."""
    if sys.stdin is None or sys.stdin.isatty():
        return None
    return sys.stdin.read()


def err(message: str) -> None:
    print(f"notify_slack: {message}", file=sys.stderr)


def main(
    argv: Sequence[str],
    *,
    stdin_text: Callable[[], str | None] = read_stdin,
    runner: Runner = run_security,
    poster: Poster = http_post,
) -> int:
    raw = " ".join(argv) if argv else stdin_text()
    text = (raw or "").strip()
    if not text:
        err("mensagem vazia; passe o texto pelo stdin (heredoc). Nada enviado.")
        return 2
    if len(text) > MAX_CHARS:
        err(f"mensagem com mais de {MAX_CHARS} caracteres. Nada enviado.")
        return 2

    try:
        url = read_webhook_url(runner)
    except KeychainError as exc:
        err(f"{exc}; aviso não enviado.")
        return 1
    if url is None:
        err(f"segredo '{KEYCHAIN_SERVICE}' não encontrado no Keychain; aviso não enviado.")
        return 0

    # As mensagens de erro nunca incluem a URL nem o texto da exceção (que pode citá-la).
    try:
        status = poster(url, build_payload(text))
    except urllib.error.HTTPError as exc:
        err(f"o Slack recusou o aviso (HTTP {exc.code}).")
        return 1
    except (OSError, http.client.HTTPException, ValueError) as exc:
        err(f"falha no envio ({type(exc).__name__}).")
        return 1
    if status != 200:
        err(f"resposta inesperada do Slack (HTTP {status}).")
        return 1
    print("notify_slack: aviso enviado.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
