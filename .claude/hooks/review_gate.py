#!/usr/bin/env python3
"""Portão de revisão antes do PR (hook do Claude Code).

Subcomandos:

  record  Hook PostToolUse (matcher "Skill") e UserPromptSubmit. Quando /code-review ou
          /security-review roda sobre o HEAD, grava um marcador para esse commit.
  gate    Hook PreToolUse (matcher "Bash"). Bloqueia a criação de PR (`gh pr create`,
          `gh pr new` ou `gh api .../pulls` com POST) se faltar alguma revisão no commit do PR
          ou se o corpo do PR não resumir os achados.
  status  Uso manual: mostra o que falta para o HEAD atual.

Os marcadores ficam em `<git-common-dir>/be-my-ears/reviews/<sha>/`, fora da árvore
versionada. Um commit novo muda o HEAD e invalida as revisões anteriores.

O /security-review é dispensado quando o diff contra a base só tem arquivos `*.md`.

Limites conhecidos (é uma salvaguarda de processo, não uma barreira de segurança):
- quem tem acesso ao disco consegue criar marcadores à mão;
- para skills que rodam inline, o PostToolUse dispara quando a skill é carregada, não quando
  a revisão termina (skills em fork, como o /code-review, disparam ao terminar);
- a detecção de comandos cobre as formas comuns de shell, não todas.
A revisão humana do PR continua sendo o controle real.

Só usa a biblioteca padrão e roda com o `python3` do sistema (3.9+).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import cast

REVIEWS = ("code-review", "security-review")
BASE_CANDIDATES = ("origin/main", "main")
REVIEW_LEVELS = frozenset({"low", "medium", "high", "xhigh", "max", "ultra"})

# `gh` em posição de comando: início de linha, depois de ; & | ( { $( ou de palavras como
# then/do/else/eval/xargs, ou dentro de `sh -c "..."`. Aceita atribuições (GH_TOKEN=$(...))
# e prefixos como `env` antes do gh. Texto que só menciona o comando (echo "...", corpo de
# heredoc no meio da linha) não conta. A crase fica de fora de propósito: em markdown (corpo
# de PR, comentários) ela marca código, e bloquear essas menções atrapalharia mais que ajudaria.
_CMD_START = (
    r"(?:^|[;&|({]|\$\(|\b(?:then|do|else|eval|xargs)\s"
    r"|\b(?:ba|z|da)?sh\s+(?:-\w+\s+)*-\w*c\s+[\"'])"
)
_PREFIXES = (
    r"(?:(?:[A-Za-z_]\w*=(?:\$\([^)]*\)|\"[^\"]*\"|'[^']*'|\S*)"
    r"|env|command|exec|time|sudo|nohup)\s+)*"
)
GH_RE = re.compile(_CMD_START + r"\s*" + _PREFIXES + r"(?:\S*/)?gh\s+", re.MULTILINE)
PR_CREATE_RE = re.compile(r"pr\s+(?:create|new)\b")
API_PULLS_RE = re.compile(r"api\s[^;&|\n]*/pulls(?![\w/])")
API_WRITE_RE = re.compile(
    r"(?:\s-[fF]\s|\s--(?:field|raw-field|input)\b|(?:-X|--method)[\s=]*POST\b)"
)
SLASH_RE = re.compile(r"^\s*/(code-review|security-review)\b(.*)$", re.DOTALL)
SEPARATORS = frozenset({";", "&&", "||", "|", "&", ")", ";;"})


class GitError(Exception):
    pass


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise GitError(result.stderr.strip() or f"git {' '.join(args)} falhou")
    return result.stdout.strip()


def head_sha(cwd: Path) -> str:
    return git(cwd, "rev-parse", "HEAD")


def resolve(cwd: Path, ref: str) -> str | None:
    try:
        return git(cwd, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    except GitError:
        return None


def markers_dir(cwd: Path, sha: str) -> Path:
    common = Path(git(cwd, "rev-parse", "--git-common-dir"))
    if not common.is_absolute():
        common = cwd / common
    return common / "be-my-ears" / "reviews" / sha


def changed_files(cwd: Path) -> list[str] | None:
    """Arquivos alterados entre a base (origin/main ou main) e o HEAD; None se não der."""
    for base in BASE_CANDIDATES:
        if resolve(cwd, base) is None:
            continue
        try:
            out = git(cwd, "diff", "--name-only", "--no-renames", f"{base}...HEAD")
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


# --- entrada do hook ---------------------------------------------------------------------


def read_input() -> dict[str, object]:
    try:
        data: object = json.load(sys.stdin)
    except ValueError:
        return {}
    return cast("dict[str, object]", data) if isinstance(data, dict) else {}


def sub_dict(data: dict[str, object], key: str) -> dict[str, object]:
    value = data.get(key)
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def str_field(data: dict[str, object], key: str) -> str:
    value = data.get(key)
    return value if isinstance(value, str) else ""


def event_cwd(data: dict[str, object]) -> Path:
    cwd = str_field(data, "cwd")
    return Path(cwd) if cwd else Path.cwd()


# --- record ------------------------------------------------------------------------------


def review_from_event(data: dict[str, object]) -> tuple[str, str] | None:
    """Nome da revisão e seus argumentos, se o evento for /code-review ou /security-review."""
    if data.get("hook_event_name") == "UserPromptSubmit":
        match = SLASH_RE.match(str_field(data, "prompt"))
        return (match.group(1), match.group(2)) if match else None
    tool_input = sub_dict(data, "tool_input")
    name = str_field(tool_input, "skill").lstrip("/").rsplit(":", 1)[-1]
    if name in REVIEWS:
        return name, str_field(tool_input, "args")
    return None


def review_targets(args: str) -> list[str]:
    """Alvos explícitos (PR, branch, caminho) nos argumentos; níveis e flags não contam."""
    targets: list[str] = []
    tokens = args.split()
    skip_next = False
    for token in tokens:
        if skip_next:
            skip_next = False
        elif token == "--max-findings":
            skip_next = True
        elif not token.startswith("-") and token not in REVIEW_LEVELS:
            targets.append(token)
    return targets


def cmd_record() -> int:
    data = read_input()
    found = review_from_event(data)
    if found is None:
        return 0
    review, args = found
    cwd = event_cwd(data)
    try:
        sha = head_sha(cwd)
        target = markers_dir(cwd, sha)
    except GitError:
        return 0
    # Revisão de outro alvo (número de PR, outra branch, um caminho) não vale para o HEAD.
    if any(resolve(cwd, t) != sha for t in review_targets(args)):
        return 0
    target.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (target / review).write_text(f"{stamp} {data.get('hook_event_name', '?')}\n")
    return 0


# --- gate --------------------------------------------------------------------------------


def find_pr_create(command: str) -> int | None:
    """Posição (no comando) onde começa uma criação de PR, ou None."""
    for match in GH_RE.finditer(command):
        rest = command[match.end() :]
        if PR_CREATE_RE.match(rest):
            return match.end()
        api = API_PULLS_RE.match(rest)
        if api:
            segment = re.split(r"[;&|\n]", rest, maxsplit=1)[0]
            if API_WRITE_RE.search(" " + segment + " "):
                return match.end()
    return None


class PrArgs:
    def __init__(self) -> None:
        self.bodies: list[str] = []
        self.body_files: list[str] = []
        self.head: str | None = None
        self.help = False


def parse_pr_args(invocation: str) -> PrArgs | None:
    """Argumentos de `gh pr create ...` até o próximo separador; None se não der para ler."""
    lexer = shlex.shlex(invocation, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    parsed = PrArgs()
    it = iter(tokens[2:] if tokens[:1] == ["pr"] else tokens)
    for token in it:
        if token in SEPARATORS:
            break
        key, eq, inline = token.partition("=")
        if key in ("--body", "-b", "--body-file", "-F", "--head", "-H") and not eq:
            inline = next(it, "")
        if key in ("--body", "-b"):
            parsed.bodies.append(inline)
        elif key in ("--body-file", "-F"):
            parsed.body_files.append(inline)
        elif key in ("--head", "-H"):
            parsed.head = inline
        elif key in ("--help", "-h"):
            parsed.help = True
    return parsed


def read_body_file(raw: str, cwd: Path) -> str | None:
    try:
        path = Path(os.path.expanduser(os.path.expandvars(raw)))
        if not path.is_absolute():
            path = cwd / path
        return path.read_text(errors="replace")
    except (OSError, RuntimeError, ValueError):
        return None


def body_problems(invocation: str, args: PrArgs | None, cwd: Path) -> tuple[str, list[str]]:
    """Texto do corpo do PR e problemas encontrados ao lê-lo."""
    if args is None:  # não deu para tokenizar: usa tudo depois de --body/-b/-F
        match = re.search(r"(?:--body|-b|--body-file|-F)\b", invocation)
        return (invocation[match.start() :] if match else ""), []
    texts = list(args.bodies)
    problems: list[str] = []
    for raw in args.body_files:
        if raw == "-":  # corpo pelo stdin (ex.: heredoc): o texto está no próprio comando
            texts.append(invocation)
            continue
        content = read_body_file(raw, cwd)
        if content is None:
            problems.append(f"não encontrei o arquivo do corpo do PR: {raw}")
        else:
            texts.append(content)
    return "\n".join(texts), problems


def target_problems(args: PrArgs | None, cwd: Path, sha: str) -> list[str]:
    """O PR precisa sair do commit revisado (HEAD)."""
    if args is not None and args.head:
        ref = args.head.split(":", 1)[-1]
        resolved = resolve(cwd, ref) or resolve(cwd, f"origin/{ref}")
        if resolved is None:
            return [f"não consegui resolver --head {args.head} para conferir as revisões."]
        if resolved != sha:
            return [
                f"--head {args.head} aponta para {resolved[:12]}, mas as revisões valem para o "
                f"HEAD ({sha[:12]})."
            ]
        return []
    try:
        branch = git(cwd, "symbolic-ref", "--quiet", "--short", "HEAD")
    except GitError:
        return []
    pushed = resolve(cwd, f"refs/remotes/origin/{branch}")
    if pushed is not None and pushed != sha:
        return [
            f"origin/{branch} está em {pushed[:12]}, diferente do HEAD revisado ({sha[:12]}). "
            "Faça push do HEAD antes de abrir o PR."
        ]
    return []


def problems_for(command: str, start: int, cwd: Path) -> list[str] | None:
    """Problemas que impedem o PR; None quando é só um pedido de ajuda (--help)."""
    invocation = command[start:]
    if invocation.startswith("api"):  # gh api .../pulls: o corpo vai em -f body=...
        args: PrArgs | None = PrArgs()
        args.bodies.append(invocation)
    else:
        args = parse_pr_args(invocation)
    if args is not None and args.help:
        return None
    try:
        sha = head_sha(cwd)
        target = markers_dir(cwd, sha)
    except GitError as exc:
        return [f"não consegui ler o repositório git ({exc})."]
    required = required_reviews(cwd)
    problems = target_problems(args, cwd, sha)
    missing = [r for r in required if not (target / r).is_file()]
    if missing:
        listed = " e ".join(f"/{r}" for r in missing)
        problems.append(f"falta rodar {listed} no HEAD atual ({sha[:12]}).")
    body, read_problems = body_problems(invocation, args, cwd)
    problems += read_problems
    unsummarized = [r for r in required if r not in body.lower()]
    if unsummarized:
        listed = " e ".join(f"/{r}" for r in unsummarized)
        problems.append(
            f"o corpo do PR precisa resumir os achados de {listed} "
            "(cite o nome da revisão; use --body ou --body-file)."
        )
    if problems and "security-review" not in required:
        problems.append("(diff só com *.md: /security-review dispensado.)")
    return problems


def block(problems: list[str]) -> int:
    lines = ["Criação de PR bloqueada pelo portão de revisão (.claude/hooks/review_gate.py):"]
    lines += [f"- {p}" for p in problems]
    lines.append(
        "Rode as revisões no commit final (um commit novo invalida as anteriores), "
        "resuma os achados no corpo do PR e tente de novo."
    )
    print("\n".join(lines), file=sys.stderr)
    return 2


def cmd_gate() -> int:
    data = read_input()
    command = str_field(sub_dict(data, "tool_input"), "command")
    start = find_pr_create(command)
    if start is None:
        return 0
    try:
        problems = problems_for(command, start, event_cwd(data))
    except Exception as exc:  # falha fechada: erro inesperado bloqueia o PR
        return block([f"erro inesperado no hook ({type(exc).__name__}: {exc})."])
    return block(problems) if problems else 0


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
