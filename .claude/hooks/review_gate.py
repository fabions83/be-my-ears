#!/usr/bin/env python3
"""Portão de revisão antes do PR (hook do Claude Code).

Subcomandos:

  record  Hook PostToolUse (matcher "Skill") e UserPromptSubmit. Quando /code-review ou
          /security-review roda, grava um marcador para o HEAD atual.
  gate    Hook PreToolUse (matcher "Bash"). Bloqueia `gh pr create` se faltar alguma
          revisão no HEAD atual ou se o corpo do PR não resumir os achados.
  status  Uso manual: mostra o que falta para o HEAD atual.

Os marcadores ficam em `<git-common-dir>/be-my-ears/reviews/<sha>/`, fora da árvore
versionada. Um commit novo muda o HEAD e invalida as revisões anteriores.

O /security-review é dispensado quando o diff contra a base só tem arquivos `*.md`.

Isto é uma salvaguarda de processo, não uma barreira de segurança: quem tem acesso ao
disco consegue criar marcadores à mão. A revisão humana do PR continua obrigatória.

Só usa a biblioteca padrão e roda com o `python3` do sistema (3.9+).
"""

from __future__ import annotations

import contextlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REVIEWS = ("code-review", "security-review")
BASE_CANDIDATES = ("origin/main", "main")

# `gh pr create` (ou o alias `gh pr new`) em posição de comando: início, depois de ; & | ( $(
# ou quebra de linha, ou dentro de `sh -c "..."`. Aceita atribuições (GH_TOKEN=$(...)) e
# prefixos como `env` antes do gh. Texto que só menciona o comando (echo "...", corpo de
# heredoc no meio da linha) não conta.
_CMD_START = r"(?:^|[;&|(\n]|\$\(|\b(?:ba|z|da)?sh\s+-c\s+[\"'])"
_PREFIXES = (
    r"(?:(?:[A-Za-z_]\w*=(?:\$\([^)]*\)|\"[^\"]*\"|'[^']*'|\S*)"
    r"|env|command|exec|time|sudo|nohup)\s+)*"
)
PR_CREATE_RE = re.compile(
    _CMD_START + r"\s*" + _PREFIXES + r"(?:\S*/)?gh\s+pr\s+(?:create|new)\b", re.MULTILINE
)
BODY_FILE_RE = re.compile(r"(?:--body-file|-F)(?:=|\s+)(\"[^\"]*\"|'[^']*'|\S+)")
SLASH_RE = re.compile(r"^\s*/(code-review|security-review)\b")


class GitError(Exception):
    pass


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise GitError(result.stderr.strip() or f"git {' '.join(args)} falhou")
    return result.stdout.strip()


def head_sha(cwd: Path) -> str:
    return git(cwd, "rev-parse", "HEAD")


def markers_dir(cwd: Path, sha: str) -> Path:
    common = Path(git(cwd, "rev-parse", "--git-common-dir"))
    if not common.is_absolute():
        common = cwd / common
    return common / "be-my-ears" / "reviews" / sha


def changed_files(cwd: Path) -> list[str] | None:
    """Arquivos alterados entre a base (origin/main ou main) e o HEAD; None se não der."""
    for base in BASE_CANDIDATES:
        try:
            git(cwd, "rev-parse", "--verify", "--quiet", base)
        except GitError:
            continue
        try:
            out = git(cwd, "diff", "--name-only", f"{base}...HEAD")
        except GitError:
            return None
        return [line for line in out.splitlines() if line]
    return None


def is_docs_only(files: list[str] | None) -> bool:
    return bool(files) and all(f.endswith(".md") for f in files or [])


def required_reviews(cwd: Path) -> list[str]:
    if is_docs_only(changed_files(cwd)):
        return ["code-review"]
    return list(REVIEWS)


def read_input() -> dict[str, Any]:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return data  # pyright: ignore[reportUnknownVariableType]


def event_cwd(data: dict[str, Any]) -> Path:
    cwd = data.get("cwd")
    return Path(cwd) if isinstance(cwd, str) and cwd else Path.cwd()


def review_from_event(data: dict[str, Any]) -> str | None:
    if data.get("hook_event_name") == "UserPromptSubmit":
        prompt = data.get("prompt")
        if isinstance(prompt, str):
            match = SLASH_RE.match(prompt)
            if match:
                return match.group(1)
        return None
    tool_input = data.get("tool_input")
    if isinstance(tool_input, dict):
        skill = tool_input.get("skill")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        if isinstance(skill, str):
            name = skill.lstrip("/").rsplit(":", 1)[-1]
            if name in REVIEWS:
                return name
    return None


def cmd_record() -> int:
    data = read_input()
    review = review_from_event(data)
    if review is None:
        return 0
    cwd = event_cwd(data)
    try:
        sha = head_sha(cwd)
        target = markers_dir(cwd, sha)
    except GitError:
        return 0
    target.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (target / review).write_text(f"{stamp} {data.get('hook_event_name', '?')}\n")
    return 0


def body_text(command: str, cwd: Path) -> str:
    text = command
    for match in BODY_FILE_RE.finditer(command):
        raw = match.group(1).strip("\"'")
        if raw == "-":
            continue
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = cwd / path
        with contextlib.suppress(OSError):
            text += "\n" + path.read_text(errors="replace")
    return text


def problems_for(command: str, cwd: Path) -> list[str]:
    try:
        sha = head_sha(cwd)
        target = markers_dir(cwd, sha)
    except GitError as exc:
        return [f"não consegui ler o repositório git ({exc})."]
    required = required_reviews(cwd)
    problems: list[str] = []
    missing = [r for r in required if not (target / r).is_file()]
    if missing:
        listed = " e ".join(f"/{r}" for r in missing)
        problems.append(f"falta rodar {listed} no HEAD atual ({sha[:12]}).")
    text = body_text(command, cwd).lower()
    unsummarized = [r for r in required if r not in text]
    if unsummarized:
        listed = " e ".join(f"/{r}" for r in unsummarized)
        problems.append(
            f"o corpo do PR precisa resumir os achados de {listed} "
            "(cite o nome da revisão; use --body ou --body-file)."
        )
    if problems and "security-review" not in required:
        problems.append("(diff só com *.md: /security-review dispensado.)")
    return problems


def cmd_gate() -> int:
    data = read_input()
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        return 0
    command = tool_input.get("command")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    if not isinstance(command, str) or not PR_CREATE_RE.search(command):
        return 0
    if re.search(r"(?:^|\s)--help\b", command):
        return 0
    problems = problems_for(command, event_cwd(data))
    if not problems:
        return 0
    lines = ["`gh pr create` bloqueado pelo portão de revisão (.claude/hooks/review_gate.py):"]
    lines += [f"- {p}" for p in problems]
    lines.append(
        "Rode as revisões no commit final (um commit novo invalida as anteriores), "
        "resuma os achados no corpo do PR e tente de novo."
    )
    print("\n".join(lines), file=sys.stderr)
    return 2


def cmd_status() -> int:
    cwd = Path.cwd()
    try:
        sha = head_sha(cwd)
        target = markers_dir(cwd, sha)
    except GitError as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 1
    print(f"HEAD: {sha}")
    for review in required_reviews(cwd):
        state = "ok" if (target / review).is_file() else "FALTA"
        print(f"/{review}: {state}")
    return 0


def main(argv: list[str]) -> int:
    commands = {"record": cmd_record, "gate": cmd_gate, "status": cmd_status}
    if len(argv) != 2 or argv[1] not in commands:
        print(f"uso: {Path(argv[0]).name} {{{'|'.join(commands)}}}", file=sys.stderr)
        return 1
    return commands[argv[1]]()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
