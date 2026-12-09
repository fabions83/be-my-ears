"""Testes de scripts/notify_slack.py, sem rede e sem Keychain (os dois são simulados)."""

from __future__ import annotations

import http.client
import importlib.util
import json
import subprocess
import sys
import urllib.error
from collections.abc import Sequence
from email.message import Message
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "notify_slack.py"
# URL fictícia: só precisa ter o prefixo dos webhooks do Slack.
FAKE_URL = "https://hooks.slack.com/services/TFAKE/BFAKE/fake-secret-value"


def load_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("notify_slack", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ns = load_module()


def keychain(stdout: str = FAKE_URL + "\n", returncode: int = 0):
    calls: list[list[str]] = []

    def runner(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        calls.append(list(args))
        return subprocess.CompletedProcess(list(args), returncode, stdout=stdout, stderr="")

    return runner, calls


class FakePoster:
    def __init__(self, status: int = 200, error: Exception | None = None) -> None:
        self.status = status
        self.error = error
        self.calls: list[tuple[str, bytes]] = []

    def __call__(self, url: str, body: bytes) -> int:
        self.calls.append((url, body))
        if self.error is not None:
            raise self.error
        return self.status


def run(argv: list[str], *, runner=None, poster=None, stdin: str = "") -> int:
    if runner is None:
        runner, _ = keychain()
    return ns.main(
        argv,
        stdin_text=lambda: stdin,
        runner=runner,
        poster=poster if poster is not None else FakePoster(),
    )


def test_posts_text_without_link_previews() -> None:
    poster = FakePoster()
    assert run(["Peguei", "a BME-5"], poster=poster) == 0
    ((url, body),) = poster.calls
    assert url == FAKE_URL
    assert json.loads(body) == {
        "text": "Peguei a BME-5",
        "unfurl_links": False,
        "unfurl_media": False,
    }


def test_reads_keychain_item_for_current_user() -> None:
    runner, calls = keychain()
    assert run(["oi"], runner=runner) == 0
    (cmd,) = calls
    assert cmd[:2] == ["security", "find-generic-password"]
    assert cmd[cmd.index("-s") + 1] == "bme-agentes-webhook"
    assert "-w" in cmd


def test_reads_message_from_stdin() -> None:
    poster = FakePoster()
    assert run([], stdin="  texto do stdin\n", poster=poster) == 0
    assert json.loads(poster.calls[0][1])["text"] == "texto do stdin"


def test_missing_secret_warns_and_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    runner, _ = keychain(stdout="", returncode=44)  # 44 = item não existe
    poster = FakePoster()
    assert run(["oi"], runner=runner, poster=poster) == 0
    assert poster.calls == []
    assert "não encontrado" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("stdout", "returncode"),
    [
        ("", 51),  # acesso negado / Keychain trancado
        ("https://example.com/not-slack\n", 0),  # valor que não é webhook do Slack
    ],
)
def test_unreadable_secret_exits_one(
    stdout: str, returncode: int, capsys: pytest.CaptureFixture[str]
) -> None:
    runner, _ = keychain(stdout=stdout, returncode=returncode)
    poster = FakePoster()
    assert run(["oi"], runner=runner, poster=poster) == 1
    assert poster.calls == []
    err = capsys.readouterr().err
    assert "não enviado" in err
    assert "example.com" not in err


def test_keychain_timeout_exits_one() -> None:
    def runner(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(list(args), 10)

    poster = FakePoster()
    assert run(["oi"], runner=runner, poster=poster) == 1
    assert poster.calls == []


def test_no_security_binary_exits_zero() -> None:
    def runner(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("security")

    poster = FakePoster()
    assert run(["oi"], runner=runner, poster=poster) == 0
    assert poster.calls == []


@pytest.mark.parametrize("text", ["", "   ", "x" * 3001])
def test_rejects_empty_or_long_message(text: str) -> None:
    poster = FakePoster()
    assert run([text], poster=poster) == 2
    assert poster.calls == []


def test_no_args_and_terminal_stdin_does_not_hang() -> None:
    poster = FakePoster()
    assert ns.main([], stdin_text=lambda: None, runner=keychain()[0], poster=poster) == 2
    assert poster.calls == []


def test_escapes_slack_control_sequences() -> None:
    poster = FakePoster()
    assert run(["<!channel> a < b & c <@U123>"], poster=poster) == 0
    text = json.loads(poster.calls[0][1])["text"]
    assert text == "&lt;!channel&gt; a &lt; b &amp; c &lt;@U123&gt;"


@pytest.mark.parametrize(
    "poster",
    [
        FakePoster(status=500),
        FakePoster(error=urllib.error.HTTPError(FAKE_URL, 404, "no_service", Message(), None)),
        FakePoster(error=urllib.error.URLError(f"falhou em {FAKE_URL}")),
        FakePoster(error=TimeoutError()),
        FakePoster(error=http.client.IncompleteRead(b"")),
        FakePoster(error=ValueError(f"unknown url type: {FAKE_URL}")),
    ],
)
def test_send_failure_exits_one_without_leaking_url(
    poster: FakePoster, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(["oi"], poster=poster) == 1
    out = capsys.readouterr()
    assert "hooks.slack.com" not in out.out + out.err
    assert "fake-secret" not in out.out + out.err


def test_success_output_does_not_leak_url(capsys: pytest.CaptureFixture[str]) -> None:
    assert run(["oi"]) == 0
    out = capsys.readouterr()
    assert "hooks.slack.com" not in out.out + out.err


def test_cli_without_keychain_item_exits_zero(tmp_path: Path) -> None:
    """Roda o script de verdade, com um `security` falso no PATH que não acha o item."""
    fake = tmp_path / "security"
    fake.write_text("#!/bin/sh\nexit 44\n")
    fake.chmod(0o755)
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        input="Título com 'aspas' e $(echo nada)\n",
        capture_output=True,
        text=True,
        env={"PATH": str(tmp_path), "USER": "test"},
        check=False,
    )
    assert result.returncode == 0
    assert "não encontrado" in result.stderr
