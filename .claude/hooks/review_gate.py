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
documentação. Arquivos `.md` que configuram agentes (qualquer coisa dentro de `.claude/` ou
`.claude-plugin/`, `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `SKILL.md`) não contam.

Limites conhecidos (é uma salvaguarda de processo, não uma barreira de segurança):
- quem tem acesso ao disco consegue criar marcadores à mão;
- o marcador é gravado quando a revisão começa, não quando termina: o UserPromptSubmit dispara
  quando o usuário digita o comando, e o PostToolUse de uma skill inline dispara quando ela é
  carregada (skills em fork, como o /code-review, disparam ao terminar). Uma revisão
  interrompida logo no início ainda conta;
- uma skill de qualquer plugin chamada `<plugin>:code-review` conta como /code-review;
- a detecção lê o comando como texto: cobre as formas comuns de shell, mas não interpreta
  tudo (ex.: aliases, scripts que chamam o gh por dentro, `$(...)` que não seja
  `--body "$(cat arquivo)"`). Texto entre aspas só conta dentro de `sh -c`, `eval` e `"$(...)"`;
- o hook roda antes do comando: um arquivo de corpo escrito no mesmo comando (`cat > b.md ...;
  gh pr create -F b.md`) é lido na versão anterior. Escreva o corpo num passo separado;
- a dispensa do /security-review compara com origin/main (ou main), não com o `--base` do PR;
- `cd`/`pushd` ou git que muda o repositório (commit, push, reset...) antes do gh no mesmo
  comando bloqueia, mesmo dentro de texto: rode-os num comando separado;
- texto livre depois do slash command (`/code-review high foque no hook`) é lido como alvo, e
  a revisão não é gravada: use só nível, flags e refs.
Formas ainda não detectadas: flags curtas agrupadas (`-dH outra`), heredoc entregue a um shell
(`bash <<EOF`), atribuições com aspas aninhadas, `time -p`/`stdbuf`, head dentro de GraphQL ou
de `--input`, e Markdown de instruções de outros agentes (ex.: copilot-instructions.md).
A revisão humana do PR continua sendo o controle real.

Só usa a biblioteca padrão e roda com o `python3` do sistema (3.9+). O CI roda os testes do
hook também no Python 3.9.
"""

from __future__ import annotations

import contextlib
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
# Markdown que configura agentes (comparação sem diferenciar maiúsculas).
AGENT_DOCS = frozenset({"claude.md", "claude.local.md", "agents.md", "skill.md"})
AGENT_DIRS = frozenset({".claude", ".claude-plugin"})

# `gh` em posição de comando: início de linha, depois de ; & | ( { $( ou de then/do/else/eval,
# ou dentro de `sh -c "..."`. Aceita atribuições (GH_TOKEN=$(...)) e prefixos como `env`,
# `timeout 60`, `nice -n 5` e `xargs -n1` antes do gh. Texto que só menciona o comando
# (echo "...", corpo de heredoc no meio da linha) não conta. A crase fica de fora de propósito:
# em markdown (corpo de PR, comentários) ela marca código, e bloquear essas menções
# atrapalharia mais que ajudaria.
_CMD_START = (
    r"(?:^|[;&|({)]|\$\(|\b(?:if|elif|while|until|then|do|else|eval|coproc)\s"
    r"|\b(?:ba|z|da)?sh\s+(?:-\w+\s+)*-\w*c\s+[\"']|\beval\s+[\"'])"
)
# Valor de flag de um prefixo: não pode ser o nome de outro prefixo, senão `sudo -u sudo -u ...`
# teria duas leituras por par e o regex levaria tempo exponencial (roda em todo comando Bash).
_WRAPPERS = r"(?:sudo|doas|xargs|watch|arch|caffeinate|env|command|exec|time|nohup|timeout|nice)"
# Valor de flag: nem flag, nem wrapper, nem atribuição (X=1), nem redirecionamento (2>&1).
_VALUE = r"(?!" + _WRAPPERS + r"\b|!|[A-Za-z_]\w*=|\d*[<>&])[^-\s]\S*"
_FLAG_VALUE = r"(?:\s+" + _VALUE + r")?"
# Cada trecho precisa ter uma só leitura: uma flag com valor (ex.: env -u X) não pode também
# casar como flag sem valor, nem o valor como outro wrapper. Senão `env -u -u ...` ou
# `timeout -s timeout -s ...` teriam 2^n leituras e o regex (que roda em todo Bash) travaria.
_PREFIXES = (
    # Valor de atribuição: $(...) com um nível de aninhamento, `...`, "...", '...' ou palavra.
    r"(?:(?:[A-Za-z_]\w*=(?:\$\((?:[^()]|\([^()]*\))*\)|`[^`]*`|\"[^\"]*\"|'[^']*'"
    r"|(?![\"'`]|\$\()\S*)"
    r"|!|(?:\S*/)?env(?:\s+-[CSu]\s+" + _VALUE + r"|\s+-(?![CSu]\b)\S+)*"
    r"|command(?:\s+-\w+)*|exec(?:\s+-a\s+" + _VALUE + r"|\s+-[cl])*|time|nohup"
    r"|(?:sudo|doas|xargs|watch|arch|caffeinate)(?:\s+-\S+" + _FLAG_VALUE + r")*"
    # 3. redirecionamento antes do comando: 2>/dev/null, >log, < arquivo, 2>&1
    r"|\d*(?:>>|&>>?|[<>]&?)\s*[^\s;&|<>]+"
    r"|timeout(?:\s+-[sk]\s+" + _VALUE + r"|\s+-(?![sk]\b)\S+)*\s+\d\S*"
    r"|nice(?:\s+-n\s+-?\d+|\s+-(?!n\b)\S+)*)\s+)*"
)
_GH_NAME = r"\\?([\"']?)(?:[^\s\"']*/)?gh\1\s+"  # gh, \gh, 'gh', "/caminho/gh"
GH_RE = re.compile(_CMD_START + r"\s*" + _PREFIXES + _GH_NAME, re.MULTILINE)
# Qualquer cd/pushd (ou env -C) antes do gh no mesmo comando. Conservador de propósito: pega
# também `bash -c 'cd x && ...'` e `if cd x; then ...`, ao custo de falsos positivos raros.
CD_RE = re.compile(r"(?<![\w./%-])(?:cd|pushd)\s|\benv\b[^;&|\n]*\s(?:-C|--chdir)\b")
# git que muda o HEAD ou o remoto antes do gh no mesmo comando: o hook veria o estado anterior.
# Só o subcomando conta (git log --grep fetch não muda nada); `branch` só com -d/-m/-f/-c.
GIT_MUTATE_RE = re.compile(
    r"\bgit(?:\s+-[Cc]\s+\S+|\s+--?[\w-]+(?:=\S+)?)*\s+"
    r"(?:commit|push|reset|checkout|switch|rebase|merge|pull|cherry-pick|revert|am|stash|fetch"
    r"|update-ref|branch\s+(?:-[dDmMfcC]\b|--(?:delete|move|force|copy)\b))\b"
    r"|\bgh\s+(?:pr\s+checkout|repo\s+sync)\b|\bGIT_(?:DIR|WORK_TREE)="
)
# Leitura pelo texto quando os argumentos não dão para ler (falha fechada).
FALLBACK_PR_RE = re.compile(
    r"(?:-R\s+\S+\s+|--repo[=\s]\S+\s+)?[\"']?pr\b[\s\S]*?\b(?:create|new)\b"
)
FALLBACK_API_RE = re.compile(r"(?:-R\s+\S+\s+|--repo[=\s]\S+\s+)?api\b[\s\S]*?(?:pulls|graphql)")
API_WRITE_HINT_RE = re.compile(
    r"(?:^|\s)-[fF]|--(?:field|raw-field|input)\b|(?:-X|--method)\s*=?\s*POST|createPullRequest"
)
# Texto entre aspas que o shell executa: `sh -c '...'`, `bash -lc "..."`, `eval '...'`.
SHELL_STRING_RE = re.compile(r"(?:\b(?:ba|z|da)?sh\s+(?:-\w+\s+)*-\w*c|\beval)\s+$")
SLASH_RE = re.compile(r"^\s*/(code-review|security-review)(?=\s|$)(.*)$", re.DOTALL)
CAT_RE = re.compile(r"\$\(\s*(?:cat\s+|<\s*)([\"']?)([^\"'\s)]+)\1\s*\)")
HEREDOC_RE = re.compile(
    r"<<-?\s*\\?([\"']?)([^\s\"'<>;&|\\]+)\1[^\n]*\n(.*?)^\s*\2\s*$", re.DOTALL | re.MULTILINE
)
HEREDOC_SUBST_RE = re.compile(r"\s*\$\(\s*cat\s*<<")
REDIRECT_IN_RE = re.compile(r"(?<![<>])<\s*([^\s<>;&|]+)")
SHELL_PUNCTUATION = frozenset("();<>|&")
MAX_BODY_BYTES = 1_000_000
STOP_TOKENS = frozenset({";", "&&", "||", "|", "&", ";;", "(", ")", "|&"})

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


def base_shas(cwd: Path) -> set[str]:
    """Commits que valem como início de uma revisão da branch inteira."""
    shas: set[str] = set()
    for base in BASE_CANDIDATES:
        sha = resolve(cwd, base)
        if sha is None:
            continue
        shas.add(sha)
        with contextlib.suppress(GitError):
            shas.add(git(cwd, "merge-base", base, "HEAD"))
    return shas


def upstream_name(cwd: Path, ref: str) -> str | None:
    try:
        return git(cwd, "rev-parse", "--abbrev-ref", ref)
    except GitError:
        return None


def changed_files(cwd: Path) -> list[str] | None:
    """Arquivos alterados entre a base (origin/main ou main) e o HEAD; None se não der."""
    for base in BASE_CANDIDATES:
        if resolve(cwd, base) is None:
            continue
        try:
            out = git(
                cwd,
                "-c",
                "core.quotePath=false",
                "diff",
                "--name-only",
                "--no-renames",
                f"{base}...HEAD",
            )
        except GitError:
            return None
        return [line for line in out.splitlines() if line]
    return None


def is_plain_doc(path: str) -> bool:
    parts = Path(path).parts
    return (
        path.endswith(".md")
        and not AGENT_DIRS.intersection(part.lower() for part in parts)
        and parts[-1].lower() not in AGENT_DOCS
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


def review_targets(args: str) -> list[tuple[str | None, str]]:
    """Alvos explícitos (PR, branch, intervalo, caminho) como (início, fim); níveis e flags
    não contam. Um alvo simples vira (None, alvo); `A...B` ou `A..B` vira (A, B)."""
    targets: list[tuple[str | None, str]] = []
    skip_next = False
    for token in args.split():
        if skip_next:
            skip_next = False
        elif token == "--max-findings":
            skip_next = True
        elif not token.startswith("-") and token not in REVIEW_LEVELS:
            if ".." in token:
                left, right = re.split(r"\.\.\.?", token, maxsplit=1)
                targets.append((left or "HEAD", right or "HEAD"))
            else:
                targets.append((None, token))
    return targets


def covers_head(cwd: Path, sha: str, left: str | None, right: str) -> bool:
    """O alvo da revisão cobre a branch inteira até o HEAD?"""
    if right.isdigit() or resolve(cwd, right) != sha:  # só dígitos = número de PR
        return False
    if left is None:
        return True
    start = resolve(cwd, left)
    return start is not None and start in base_shas(cwd)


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
    # Revisão de outro alvo (PR, outra branch, só parte da branch) não vale para o HEAD.
    if not all(covers_head(cwd, sha, left, right) for left, right in review_targets(args)):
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
    """Tokens até o fim do comando (; && || | & ( )); None se não der para ler.

    Redirecionamentos (< > << 2>&1 ...) e o alvo deles são pulados, então flags depois deles
    continuam valendo. Quem chama já corta o texto no fim da linha (segment_end).
    """
    # Comentários só começam no início de uma palavra: `Fix#1` é texto, `# it's ok` não.
    lexer = shlex.shlex(blank_comments(invocation, []), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    tokens: list[str] = []
    skip_target = False
    try:
        for token in lexer:
            if token == "\n":  # continuação de linha (barra invertida + quebra de linha)
                continue
            if skip_target:
                skip_target = False
                continue
            if token and set(token) <= SHELL_PUNCTUATION:
                if token in STOP_TOKENS:
                    break
                skip_target = True  # redirecionamento: o próximo token é o alvo
                continue
            tokens.append(token)
    except ValueError:
        return None
    return tokens


def split_flag(token: str, value_flags: frozenset[str]) -> tuple[str, str | None]:
    """Separa `--flag=valor` e `-fvalor` em (flag, valor); valor None se vier no próximo token."""
    if token.startswith("--"):
        key, eq, value = token.partition("=")
        return key, (value if eq else None)
    if len(token) > 2 and token[:2] in value_flags:
        return token[:2], token[2:].lstrip("=")
    return token, None


def is_pr_create(tokens: list[str]) -> bool:
    """`pr [flags] create|new ...`"""
    it = iter(tokens[1:])
    for token in it:
        if token in ("create", "new"):
            return True
        if not token.startswith("-"):
            return False
        key, value = split_flag(token, PR_VALUE_FLAGS)
        if key in PR_VALUE_FLAGS and value is None:
            next(it, "")
    return False


def parse_pr_args(tokens: list[str]) -> PrArgs:
    parsed = PrArgs()
    parsed.create = True
    it = iter(tokens[1:])  # pula "pr"
    for token in it:  # flags de `pr` antes do subcomando
        if token in ("create", "new"):
            break
        key, value = split_flag(token, PR_VALUE_FLAGS)
        if key in PR_VALUE_FLAGS and value is None:
            next(it, "")
    for token in it:
        if not token.startswith("-"):
            continue
        key, value = split_flag(token, PR_VALUE_FLAGS)
        if key in PR_VALUE_FLAGS and value is None:
            value = next(it, "")
        # O gh usa só o último --body/--body-file; os anteriores não vão para o PR.
        if key in ("--body", "-b"):
            parsed.bodies = [value or ""]
            parsed.body_files = []
        elif key in ("--body-file", "-F"):
            parsed.body_files = [value or ""]
            parsed.bodies = []
        elif key in ("--head", "-H"):
            parsed.head = value
        elif key in ("--help", "-h") and (value is None or value.lower() in ("true", "1")):
            parsed.help = True
    return parsed


def parse_api_args(tokens: list[str], invocation: str, cwd: Path) -> PrArgs:
    """Lê `gh api ...`; `create` indica se a chamada cria um PR."""
    parsed = PrArgs()
    endpoint = ""
    method = ""
    writes = False
    it = iter(tokens[1:])  # pula "api"
    for token in it:
        if not token.startswith("-"):
            endpoint = endpoint or token
            continue
        key, value = split_flag(token, API_VALUE_FLAGS)
        if key in API_VALUE_FLAGS and value is None:
            value = next(it, "")
        value = value or ""
        if key in ("--method", "-X"):
            method = value.upper()
        elif key in ("--field", "-F", "--raw-field", "-f"):
            writes = True
            name, _, field = value.partition("=")
            if key in ("--field", "-F") and field.startswith("@") and name in ("body", "query"):
                parsed.body_files.append(field[1:])
            elif name in ("body", "query"):
                parsed.bodies.append(field)
            elif name == "head":
                parsed.head = field
        elif key == "--input":
            writes = True
            parsed.body_files.append(value)
    endpoint = endpoint.split("?", 1)[0].rstrip("/")
    if endpoint.endswith("/pulls"):
        parsed.create = method == "POST" or (not method and writes)
    elif re.sub(r"^(?:https?://[^/]+)?/*", "", endpoint).split("/")[-1] == "graphql":
        files = list(parsed.body_files)
        files += [c.group(2) for b in parsed.bodies if (c := CAT_RE.fullmatch(b.strip()))]
        own_call = invocation[: segment_end(invocation)]
        texts = [own_call] + [read_body_file(f, cwd) or "" for f in files]
        unreadable = any(read_body_file(f, cwd) is None for f in files)
        # Query em variável ($Q) não dá para ler: falha fechada.
        dynamic = any("$" in b and not CAT_RE.fullmatch(b.strip()) for b in parsed.bodies)
        parsed.create = unreadable or dynamic or any("createPullRequest" in t for t in texts)
    return parsed


class Creation:
    def __init__(self, before: str, invocation: str, args: PrArgs | None) -> None:
        self.before = before  # texto do comando até o gh, sem comentários
        self.invocation = invocation  # texto a partir de `pr`/`api`
        self.args = args  # None quando não deu para ler os argumentos


Span = tuple[int, int]


def scan(text: str, skip: list[Span]) -> tuple[list[Span], list[Span]]:
    """Trechos entre aspas e comentários de shell (`#` no início de palavra até o fim da
    linha), pulando os trechos em `skip` (corpos de heredoc)."""
    quotes: list[Span] = []
    comments: list[Span] = []
    i, n = 0, len(text)
    while i < n:
        jump = next((end for start, end in skip if start <= i < end), None)
        if jump is not None:
            i = jump
            continue
        ch = text[i]
        if ch == "\\":
            i += 2
        elif ch in "'\"" or text.startswith("$'", i):
            ansi_c = ch == "$"  # $'...' aceita escapes como \'
            quote = "'" if ansi_c else ch
            j = i + (2 if ansi_c else 1)
            while j < n and text[j] != quote:
                j += 2 if (quote == '"' or ansi_c) and text[j] == "\\" else 1
            quotes.append((i, j))  # j == n: aspa sem fechamento
            i = j + 1
        elif ch == "#" and (i == 0 or (text[i - 1] in " \t\n;&|(" and text[i - 2 : i - 1] != "\\")):
            j = text.find("\n", i)
            j = n if j < 0 else j
            comments.append((i, j))
            i = j
        else:
            i += 1
    return quotes, comments


def quoted_spans(text: str, skip: list[Span]) -> list[Span]:
    return scan(text, skip)[0]


def blank_comments(text: str, skip: list[Span]) -> str:
    """O texto com os comentários de shell trocados por espaços (mantém as posições)."""
    for start, end in scan(text, skip)[1]:
        text = text[:start] + " " * (end - start) + text[end:]
    return text


def inside(pos: int, spans: list[Span]) -> Span | None:
    return next(((s, e) for s, e in spans if s <= pos < e), None)


def segment_end(invocation: str) -> int:
    """Fim da chamada ao gh: primeiro ; & | ou quebra de linha fora de aspas.

    Barra invertida antes da quebra de linha continua o comando na linha seguinte.
    """
    quotes = quoted_spans(invocation, [])
    i = 0
    while i < len(invocation):
        quote = inside(i, quotes)
        if quote:
            i = quote[1] + 1
        elif invocation[i] == "\\":
            i += 2
        elif invocation[i] == "&" and (
            invocation[i - 1 : i] == ">" or invocation[i + 1 : i + 2] == ">"
        ):  # 2>&1, >&2, &> são redirecionamentos, não fim de comando
            i += 1
        elif invocation[i] in ";&|\n":
            return i
        else:
            i += 1
    return len(invocation)


def real_heredocs(command: str) -> list[Span]:
    """Corpos de heredoc cujo `<<` está fora de aspas e de comentários (`echo "<<EOF"` não é
    heredoc). Cada candidato é conferido com os heredocs anteriores já aceitos."""
    bodies: list[Span] = []
    for m in HEREDOC_RE.finditer(command):
        if any(start <= m.start() < end for start, end in bodies):
            continue
        prefix = command[: m.start()]
        quotes, comments = scan(prefix, bodies)
        open_quote = any(end >= len(prefix) for _, end in quotes)
        in_comment = any(end >= len(prefix) for _, end in comments)
        if not open_quote and not in_comment:
            bodies.append(m.span(3))
    return bodies


def find_pr_creates(command: str, cwd: Path) -> list[Creation]:
    """Todas as chamadas ao gh no comando que criam um PR."""
    found: list[Creation] = []
    # Linhas dentro do corpo de um heredoc são texto, não comandos; comentários também não.
    heredocs = real_heredocs(command)
    command = blank_comments(command, heredocs)
    # Para ler os argumentos, o corpo dos heredocs vira espaços: aspas e parênteses dentro dele
    # são texto literal para o bash e confundiriam o shlex.
    command_for_tokens = command
    for start, end in heredocs:
        command_for_tokens = (
            command_for_tokens[:start] + " " * (end - start) + command_for_tokens[end:]
        )
    quotes = quoted_spans(command, heredocs)
    for match in GH_RE.finditer(command):
        if inside(match.start(), heredocs):
            continue
        quote = inside(match.start(), quotes)
        # Entre aspas é texto (ex.: "ajusta texto do gh pr create"), salvo quando a aspa é do
        # próprio nome ("gh" pr create), dentro de `sh -c '...'`/`eval '...'` ou de "$(...)".
        if (
            quote
            and quote[0] != match.start()
            # "$(...)" executa; '$(...)' entre aspas simples é texto literal
            and not (command.startswith("$(", match.start()) and command[quote[0]] == '"')
            and not SHELL_STRING_RE.search(command[: quote[0]])
        ):
            continue
        before = command[: match.end()]
        # Chamada dentro de sh -c '...' ou "$(...)": a aspa abre antes do subcomando do gh.
        enclosing = inside(match.end(), quotes)
        if enclosing is not None and enclosing[0] >= match.end():
            enclosing = None
        in_substitution = enclosing is not None and command.startswith("$(", match.start())
        in_shell_string = enclosing is not None and not in_substitution
        token_end = enclosing[1] if enclosing else len(command)
        rest = command[match.end() : token_end] if in_shell_string else command[match.end() :]
        source = command_for_tokens[match.end() : token_end]
        if in_shell_string and enclosing is not None and command[enclosing[0]] == '"':
            source = source.replace('\\"', '"')  # sh -c "...": desfaz o escape da aspa externa
        source = source[: segment_end(source)]  # nada da linha seguinte entra nos argumentos
        tokens = tokenize(source)
        while tokens and tokens[0] in ("-R", "--repo"):  # flag global antes do subcomando
            tokens = tokens[2:]
        if tokens and tokens[0].startswith("--repo="):
            tokens = tokens[1:]
        if tokens is None:  # não deu para ler: decide pelo texto da própria chamada
            own = rest[: segment_end(rest)]
            if FALLBACK_PR_RE.match(own) or (
                FALLBACK_API_RE.match(own) and API_WRITE_HINT_RE.search(own)
            ):
                found.append(Creation(before, rest, None))
        elif tokens[:1] == ["pr"] and is_pr_create(tokens):
            # Em "$(gh ...)" as aspas internas cortam a leitura: sem argumentos, falha fechada.
            found.append(Creation(before, rest, None if in_substitution else parse_pr_args(tokens)))
        elif tokens[:1] == ["api"]:
            api = parse_api_args(tokens, rest, cwd)
            if api.create:
                found.append(Creation(before, rest, None if in_substitution else api))
    # Aspa sem fechamento (ex.: $'...' mal lido) esconderia o resto do comando: falha fechada.
    open_quote = next((s for s, e in quotes if e >= len(command)), None)
    if not found and open_quote is not None:
        tail = command[open_quote:]
        if re.search(r"\bgh\b[\s\S]*?\b(?:pr\b[\s\S]*?\b(?:create|new)\b|api\b)", tail):
            found.append(Creation(command[:open_quote], tail, None))
    return found


# --- gate: verificações ------------------------------------------------------------------


def read_body_file(raw: str, cwd: Path) -> str | None:
    try:
        path = Path(os.path.expanduser(os.path.expandvars(raw)))
        if not path.is_absolute():
            path = cwd / path
        if not path.is_file():  # FIFO, /dev/zero etc. travariam o hook: falha fechada
            return None
        with path.open("rb") as handle:
            return handle.read(MAX_BODY_BYTES).decode(errors="replace")
    except (OSError, RuntimeError, ValueError):
        return None


def own_heredocs(invocation: str) -> list[re.Match[str]]:
    """Heredocs que pertencem à própria chamada ao gh (começam antes do fim dela)."""
    end = segment_end(invocation)
    return [m for m in HEREDOC_RE.finditer(invocation) if m.start() < end]


def stdin_body(invocation: str, cwd: Path) -> str | None:
    """Corpo passado pelo stdin da própria chamada ao gh: heredoc ou `< arquivo`.

    Só vale o redirecionamento que aparece antes do fim da chamada (; & | ou quebra de linha);
    um heredoc ou `<` de outro comando, ou stdin vindo de um pipe, não conta (None).
    """
    end = segment_end(invocation)
    heredocs = own_heredocs(invocation)
    if heredocs:
        return heredocs[0].group(3) if len(heredocs) == 1 else None  # vários: ambíguo
    quotes = quoted_spans(invocation, [])
    for redirect in REDIRECT_IN_RE.finditer(invocation[:end]):
        if not inside(redirect.start(), quotes):  # `<` dentro de aspas é texto
            return read_body_file(redirect.group(1), cwd)
    return None


def body_text(creation: Creation, cwd: Path) -> tuple[str, list[str]]:
    """Texto do corpo do PR e problemas encontrados ao lê-lo."""
    args = creation.args
    if args is None:  # não deu para tokenizar: não adivinha, bloqueia
        return "", [
            "não consegui ler os argumentos do comando (aspas sem par, gh dentro de "
            '"$(...)"...). Rode o gh pr create direto, com --body-file <arquivo>.'
        ]
    texts: list[str] = []
    problems: list[str] = []
    files = list(args.body_files)
    for body in args.bodies:
        if HEREDOC_SUBST_RE.match(body):  # --body "$(cat <<'EOF' ... EOF)"
            heredocs = own_heredocs(creation.invocation)
            if len(heredocs) != 1:
                problems.append(
                    "a chamada ao gh tem mais de um heredoc e não dá para saber qual é o "
                    "corpo do PR; use --body-file <arquivo>."
                )
            else:
                texts.append(heredocs[0].group(3))
            continue
        cat = CAT_RE.fullmatch(body.strip())
        # Entre aspas simples o shell não substitui: o corpo é o texto literal.
        if cat and f"'{body}'" not in creation.invocation:  # --body "$(cat arquivo)"
            files.append(cat.group(2))
        else:
            texts.append(body)
    for raw in files:
        content = stdin_body(creation.invocation, cwd) if raw == "-" else read_body_file(raw, cwd)
        if content is None:
            where = "do stdin (use --body-file <arquivo>)" if raw == "-" else raw
            problems.append(f"não consegui ler o corpo do PR {where}.")
        else:
            texts.append(content)
    return "\n".join(texts), problems


def target_problems(args: PrArgs | None, cwd: Path, sha: str) -> list[str]:
    """O PR precisa sair do commit revisado: o HEAD local e o branch no remoto."""
    problems: list[str] = []
    if args is not None and args.head and "$" in args.head:
        return [
            "--head com substituição de shell ($...) não é suportado. Omita o --head (o gh "
            "usa a branch atual) ou passe o nome da branch."
        ]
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
    pushed = {f"origin/{branch}": remote}
    if args is None or not args.head:  # branch remoto configurado, mesmo com outro nome
        for ref in ("@{push}", "@{upstream}"):
            # Branch criada a partir de origin/main herda esse upstream; isso não é o push.
            if upstream_name(cwd, ref) not in BASE_CANDIDATES and (
                resolve(cwd, ref) not in base_shas(cwd)
            ):
                pushed[ref] = resolve(cwd, ref)
    for name, remote_sha in pushed.items():
        if remote_sha is not None and remote_sha != sha:
            problems.append(
                f"{name} está em {remote_sha[:12]}, diferente do HEAD revisado ({sha[:12]}). "
                "Faça push do HEAD antes de abrir o PR."
            )
    return problems


def problems_for(creation: Creation, cwd: Path) -> list[str] | None:
    """Problemas que impedem o PR; None quando é só um pedido de ajuda (--help)."""
    args = creation.args
    if args is not None and args.help:
        return None
    before = creation.before
    if CD_RE.search(before):
        return [
            "o comando muda de diretório (cd/pushd) antes de criar o PR, e as revisões são "
            "conferidas no diretório da sessão. Crie o PR num comando separado, sem cd."
        ]
    if GIT_MUTATE_RE.search(before):
        return [
            "o comando roda git (commit/push/reset/checkout...) antes de criar o PR, e o hook "
            "confere o estado de antes do comando. Rode o git num comando separado."
        ]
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
    body, read_problems = body_text(creation, cwd)
    problems += read_problems
    unsummarized = [r for r in required if not re.search(rf"(?<![\w-]){r}(?![\w-])", body, re.I)]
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
    try:
        data = read_input()
        command = str_field(sub_dict(data, "tool_input"), "command")
        cwd = event_cwd(data)
        problems: list[str] = []
        for creation in find_pr_creates(command, cwd):
            problems += problems_for(creation, cwd) or []
    except Exception as exc:  # falha fechada: erro inesperado bloqueia o PR
        return block([f"erro inesperado no hook ({type(exc).__name__}: {exc})."])
    return block(list(dict.fromkeys(problems))) if problems else 0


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
