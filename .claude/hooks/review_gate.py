#!/usr/bin/env python3
"""Portão de revisão antes do PR (hook do Claude Code).

Subcomandos:

  record  Hook PostToolUse (matcher "Skill") e UserPromptSubmit. Quando /code-review ou
          /security-review roda sobre o HEAD, grava um marcador para esse commit.
  gate    Hook PreToolUse (matcher "Bash"). Bloqueia a criação de PR (`gh pr create`,
          `gh pr new`, `gh api .../pulls` com POST ou a mutation GraphQL `createPullRequest`)
          se faltar alguma revisão no commit do PR ou se o corpo do PR não resumir os achados.
  status  Uso manual: mostra o que falta para o HEAD atual.

Os marcadores ficam em `<git-common-dir>/be-my-ears/reviews/<sha>/`, fora da árvore
versionada. Um commit novo muda o HEAD e invalida as revisões anteriores.

O /security-review é dispensado quando o diff contra a base só tem arquivos `*.md` de
documentação. Arquivos `.md` que configuram agentes (qualquer coisa em `.claude/`, `CLAUDE.md`,
`AGENTS.md`) não contam como documentação.

Limites conhecidos (é uma salvaguarda de processo, não uma barreira de segurança):
- quem tem acesso ao disco consegue criar marcadores à mão;
- o marcador é gravado quando a revisão começa, não quando termina: o UserPromptSubmit dispara
  quando o usuário digita o comando, e o PostToolUse de uma skill inline dispara quando ela é
  carregada (skills em fork, como o /code-review, disparam ao terminar). Uma revisão
  interrompida logo no início ainda conta;
- uma skill de qualquer plugin chamada `<plugin>:code-review` conta como /code-review;
- a detecção de comandos cobre as formas comuns de shell, não todas, e não expande `$(...)`
  (exceto `--body "$(cat arquivo)"`).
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
AGENT_DOCS = frozenset({"CLAUDE.md", "CLAUDE.local.md", "AGENTS.md"})

# `gh` em posição de comando: início de linha, depois de ; & | ( { $( ou de then/do/else/eval,
# ou dentro de `sh -c "..."`. Aceita atribuições (GH_TOKEN=$(...)) e prefixos como `env`,
# `timeout 60`, `nice -n 5` e `xargs -n1` antes do gh. Texto que só menciona o comando
# (echo "...", corpo de heredoc no meio da linha) não conta. A crase fica de fora de propósito:
# em markdown (corpo de PR, comentários) ela marca código, e bloquear essas menções
# atrapalharia mais que ajudaria.
_CMD_START = (
    r"(?:^|[;&|({]|\$\(|\b(?:then|do|else|eval)\s"
    r"|\b(?:ba|z|da)?sh\s+(?:-\w+\s+)*-\w*c\s+[\"'])"
)
_PREFIXES = (
    r"(?:(?:[A-Za-z_]\w*=(?:\$\([^)]*\)|\"[^\"]*\"|'[^']*'|\S*)"
    r"|env(?:\s+-\S+)*|command|exec|time|sudo|nohup"
    r"|timeout(?:\s+-\S+)*\s+\S+|nice(?:\s+-n\s+\S+|\s+-\S+)*"
    r"|xargs(?:\s+-\S+(?:\s+\d+)?)*)\s+)*"
)
GH_RE = re.compile(_CMD_START + r"\s*" + _PREFIXES + r"(?:\S*/)?gh\s+", re.MULTILINE)
# `pr`, flags opcionais (ex.: `-R dono/repo`) e então `create` ou `new`.
PR_CREATE_RE = re.compile(r"pr\s+(?:-\S+(?:\s+[^-\s]\S*)?\s+)*(?:create|new)\b")
SLASH_RE = re.compile(r"^\s*/(code-review|security-review)(?=\s|$)(.*)$", re.DOTALL)
CAT_RE = re.compile(r"\$\(\s*cat\s+([\"']?)([^\"'\s)]+)\1\s*\)")
SEPARATORS = frozenset({";", "&&", "||", "|", "&", ")", ";;"})

# Flags de `gh pr create` que recebem valor (o valor não é lido como flag).
PR_VALUE_FLAGS = frozenset(
    {
        "--title", "-t", "--base", "-B", "--label", "-l", "--assignee", "-a",
        "--reviewer", "-r", "--milestone", "-m", "--project", "-p", "--template", "-T",
        "--repo", "-R", "--head", "-H", "--body", "-b", "--body-file", "-F", "--recover",
    }
)  # fmt: skip
# Flags de `gh api` que recebem valor.
API_VALUE_FLAGS = frozenset(
    {
        "--method", "-X", "--field", "-F", "--raw-field", "-f", "--input", "--header", "-H",
        "--jq", "-q", "--template", "-t", "--hostname", "--cache", "--preview", "-p",
    }
)  # fmt: skip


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


def is_plain_doc(path: str) -> bool:
    return (
        path.endswith(".md")
        and not path.startswith(".claude/")
        and Path(path).name not in AGENT_DOCS
    )


def is_docs_only(files: list[str] | None) -> bool:
    return bool(files) and all(is_plain_doc(f) for f in files or [])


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
    """Alvos explícitos (PR, branch, intervalo, caminho); níveis e flags não contam.

    Num intervalo `A...B` ou `A..B`, o alvo é o lado direito (vazio = HEAD).
    """
    targets: list[str] = []
    skip_next = False
    for token in args.split():
        if skip_next:
            skip_next = False
        elif token == "--max-findings":
            skip_next = True
        elif not token.startswith("-") and token not in REVIEW_LEVELS:
            right = re.split(r"\.\.\.?", token)[-1] if ".." in token else token
            targets.append(right or "HEAD")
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


# --- gate: leitura do comando ------------------------------------------------------------


class PrArgs:
    def __init__(self) -> None:
        self.bodies: list[str] = []
        self.body_files: list[str] = []
        self.head: str | None = None
        self.help = False
        self.create = False


def tokenize(invocation: str) -> list[str] | None:
    """Tokens do comando até o próximo separador de shell; None se não der para ler."""
    lexer = shlex.shlex(invocation, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    tokens: list[str] = []
    try:
        for token in lexer:
            if token in SEPARATORS:
                break
            tokens.append(token)
    except ValueError:
        return None
    return tokens


def parse_pr_args(invocation: str) -> PrArgs | None:
    """Argumentos de `gh pr [flags] create ...`; None se não der para ler."""
    tokens = tokenize(invocation)
    if tokens is None:
        return None
    parsed = PrArgs()
    parsed.create = True
    it = iter(tokens[1:])  # pula "pr"
    for token in it:  # flags de `pr` antes do subcomando
        if token in ("create", "new"):
            break
        if token in PR_VALUE_FLAGS:
            next(it, "")
    for token in it:
        key, eq, value = token.partition("=")
        if not key.startswith("-"):
            continue
        if key in PR_VALUE_FLAGS and not eq:
            value = next(it, "")
        if key in ("--body", "-b"):
            parsed.bodies.append(value)
        elif key in ("--body-file", "-F"):
            parsed.body_files.append(value)
        elif key in ("--head", "-H"):
            parsed.head = value
        elif key in ("--help", "-h"):
            parsed.help = True
    return parsed


def parse_api_args(invocation: str) -> PrArgs | None:
    """Lê `gh api ...`; `create` indica se a chamada cria um PR. None se não der para ler."""
    tokens = tokenize(invocation)
    if tokens is None:
        return None
    parsed = PrArgs()
    endpoint = ""
    method = ""
    writes = False
    it = iter(tokens[1:])  # pula "api"
    for token in it:
        key, eq, value = token.partition("=") if token.startswith("--") else (token, "", "")
        if not key.startswith("-"):
            endpoint = endpoint or token
            continue
        if key in API_VALUE_FLAGS and not eq:
            value = next(it, "")
        if key in ("--method", "-X"):
            method = value.upper()
        elif key in ("--field", "-F", "--raw-field", "-f"):
            writes = True
            name, _, field = value.partition("=")
            if key in ("--field", "-F") and field.startswith("@"):
                parsed.body_files.append(field[1:])
            elif name == "body":
                parsed.bodies.append(field)
            elif name == "head":
                parsed.head = field
            elif name == "query":
                parsed.bodies.append(field)
        elif key == "--input":
            writes = True
            parsed.body_files.append(value)
    endpoint = endpoint.split("?", 1)[0].rstrip("/")
    if endpoint.endswith("/pulls"):
        parsed.create = method == "POST" or (not method and writes)
    elif endpoint == "graphql":
        parsed.create = "createPullRequest" in invocation
    return parsed


def find_pr_create(command: str) -> tuple[str, PrArgs | None] | None:
    """A invocação que cria um PR (texto a partir de `pr`/`api`) e seus argumentos."""
    for match in GH_RE.finditer(command):
        rest = command[match.end() :]
        if PR_CREATE_RE.match(rest):
            return rest, parse_pr_args(rest)
        if re.match(r"api\s", rest):
            api = parse_api_args(rest)
            if api is not None and api.create:
                return rest, api
            if api is None and re.search(r"/pulls\b|createPullRequest", rest):
                return rest, None  # não deu para ler: trata como criação (falha fechada)
    return None


# --- gate: verificações ------------------------------------------------------------------


def read_body_file(raw: str, cwd: Path) -> str | None:
    try:
        path = Path(os.path.expanduser(os.path.expandvars(raw)))
        if not path.is_absolute():
            path = cwd / path
        return path.read_text(errors="replace")
    except (OSError, RuntimeError, ValueError):
        return None


def body_text(invocation: str, args: PrArgs | None, cwd: Path) -> tuple[str, list[str]]:
    """Texto do corpo do PR e problemas encontrados ao lê-lo."""
    if args is None:  # não deu para tokenizar: usa tudo depois de --body/-b/-F
        match = re.search(r"(?:--body|-b|--body-file|-F)\b", invocation)
        return (invocation[match.start() :] if match else invocation), []
    texts: list[str] = []
    files = list(args.body_files)
    for body in args.bodies:
        cat = CAT_RE.fullmatch(body.strip())
        if cat:  # --body "$(cat arquivo)"
            files.append(cat.group(2))
        else:
            texts.append(body)
    problems: list[str] = []
    for raw in files:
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
    """O PR precisa sair do commit revisado: o HEAD local e o branch no remoto."""
    problems: list[str] = []
    if args is not None and args.head:
        branch = args.head.split(":", 1)[-1]
        local = resolve(cwd, branch)
        remote = resolve(cwd, f"refs/remotes/origin/{branch}")
        if local is None and remote is None:
            return [f"não consegui resolver o head {args.head} para conferir as revisões."]
        if local is not None and local != sha:
            problems.append(
                f"o head {args.head} aponta para {local[:12]}, mas as revisões valem para o "
                f"HEAD ({sha[:12]})."
            )
    else:
        try:
            branch = git(cwd, "symbolic-ref", "--quiet", "--short", "HEAD")
        except GitError:
            return []
        remote = resolve(cwd, f"refs/remotes/origin/{branch}")
    if remote is not None and remote != sha:
        problems.append(
            f"origin/{branch} está em {remote[:12]}, diferente do HEAD revisado ({sha[:12]}). "
            "Faça push do HEAD antes de abrir o PR."
        )
    return problems


def problems_for(invocation: str, args: PrArgs | None, cwd: Path) -> list[str] | None:
    """Problemas que impedem o PR; None quando é só um pedido de ajuda (--help)."""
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
    body, read_problems = body_text(invocation, args, cwd)
    problems += read_problems
    unsummarized = [r for r in required if r not in body.lower()]
    if unsummarized:
        listed = " e ".join(f"/{r}" for r in unsummarized)
        problems.append(
            f"o corpo do PR precisa resumir os achados de {listed} (cite o nome da revisão; "
            'use --body, --body-file ou --body "$(cat arquivo)")'
        )
    if problems and "security-review" not in required:
        problems.append("(diff só com *.md de documentação: /security-review dispensado.)")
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
    try:
        found = find_pr_create(command)
        if found is None:
            return 0
        problems = problems_for(*found, event_cwd(data))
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
