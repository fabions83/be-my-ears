#!/usr/bin/env python3
"""Portão de revisão antes do PR (hook do Claude Code).

Regra: um PR só é criado depois de /code-review e /security-review terem rodado no commit
atual (HEAD), e o corpo do PR precisa mencionar as revisões exigidas. O /security-review é
dispensado quando o diff só tem Markdown de documentação.

No PR, o hook verifica só esses dois skills. A revisão do agente `code-reviewer`, também
obrigatória (`.claude/agents/implementer.md`, "Antes do PR"), não deixa rastro que o hook
consiga ler: quem a confere é o humano, pelo corpo do PR. O subcomando `stop` cuida de outra
coisa: da parada do `implementer` antes do PR (ADR-0011).

Subcomandos (ligados em .claude/settings.json):

  record  PostToolUse (Skill) e UserPromptSubmit: quando uma das revisões roda sobre o HEAD
          (sem alvo, ou com o nome da branch atual como alvo), grava um marcador em
          `<git-common-dir>/be-my-ears/reviews/<sha>/<revisão>`.
  gate    PreToolUse (Bash): bloqueia (exit 2) a criação de PR que não cumpre a regra.
  stop    SubagentStop (matcher `implementer`): quando o `implementer` vai encerrar sem uma
          linha `PR: <link>` nem `Dados de retomada:` na última mensagem, pede que ele
          continue (ADR-0011 e ADR-0015). Um contador por agente e por commit, em
          `<git-common-dir>/be-my-ears/stops/<agent_id>/<sha>`, limita a STOP_MAX_BLOCKS
          pedidos no mesmo HEAD: depois disso a parada passa, e não há loop. A parada com
          uma dessas linhas zera o contador.
  status  Uso manual: mostra o que falta para o HEAD atual.

Como o gate decide
------------------
Em vez de tentar entender todas as formas de shell que criam um PR, o gate aceita uma
**única forma**, sozinha no comando:

    [GH_TOKEN=$(gh auth token --user <conta>)] gh pr create [flags] --body-file <arquivo>

Qualquer outro comando que pareça criar PR (gh pr create/new em outra forma, gh api com
POST em .../pulls ou a mutation createPullRequest) é bloqueado com uma mensagem mostrando a
forma aceita. Isso inclui comandos que só *mencionam* `gh pr create` num texto: nesse caso,
ponha o texto num arquivo (ex.: `git commit -F arquivo`).

Limites: é uma trava de processo, não uma barreira de segurança. O controle real é a revisão
humana do PR na `main` protegida. Limites conhecidos:
- quem quiser burlar de propósito consegue: variáveis, aliases, scripts, query GraphQL lida
  de arquivo, marcador criado à mão;
- o marcador é gravado quando a revisão começa, não quando termina;
- sem `python3` no PATH o hook não roda e não bloqueia (forçar o bloqueio travaria todo Bash);
- falsos positivos conservadores: menções em texto, `gh api .../pulls -X GET -f ...`.

Só usa a biblioteca padrão e roda com o `python3` do sistema (3.9+).
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import cast

REVIEWS = ("code-review", "security-review")
BASES = ("origin/main", "main")
# `ultra` fica de fora: roda na nuvem sobre o que foi publicado, não sobre o HEAD local.
REVIEW_LEVELS = frozenset({"low", "medium", "high", "xhigh", "max"})
MAX_BODY_CHARS = 1_000_000

# Markdown que configura agentes não conta como "só documentação".
AGENT_DIRS = frozenset({".claude", ".claude-plugin"})
AGENT_FILES = frozenset({"claude.md", "claude.local.md", "agents.md", "skill.md"})
# Docs do fluxo de agentes, lidos sob demanda (ADR-0007): também configuram agentes.
# Caminho exato: um doc novo do fluxo entra aqui e em tests/test_review_gate.py (ADR-0010).
AGENT_PATHS = frozenset({"docs/fluxo-agentes.md", "docs/avisos-slack.md"})

# Flags aceitas na forma canônica: VALUE_FLAGS recebem um valor, SWITCH_FLAGS não.
VALUE_FLAGS = frozenset(
    {"--title", "-t", "--body-file", "-F", "--base", "-B", "--label", "-l",
     "--assignee", "-a", "--reviewer", "-r", "--milestone", "-m", "--project", "-p"}
)  # fmt: skip
SWITCH_FLAGS = frozenset({"--draft", "-d", "--dry-run", "--no-maintainer-edit"})

TOKEN_PREFIX_RE = re.compile(r"^\s*GH_TOKEN=\$\(gh auth token(?: --user [\w-]+)?\)\s+")
SLASH_RE = re.compile(r"^\s*/(code-review|security-review)(?=\s|$)(.*)$", re.DOTALL)
SHELL_OPERATORS = frozenset("();<>|&")
# Caracteres que o shell pode expandir (variáveis, comandos, chaves, curingas, ~). Como o shlex
# tira as aspas, o gate recusa todos, mesmo quando estavam entre aspas: é conservador.
EXPANSION_CHARS = frozenset("$`{}*?[]~")
# `gh api` cria PR com POST em .../pulls (com ou sem / e query no fim); GET é só leitura.
PULLS_ENDPOINT_RE = re.compile(r"/pulls/?(?![\w/-])")
API_WRITE_RE = re.compile(
    r"(?:^|\s)(?:-[fF]|--field|--raw-field|--input|(?:-X|--method)[\s=]*POST)", re.IGNORECASE
)

# Parada do `implementer` (subcomando stop, ADR-0011 e ADR-0015): a última mensagem precisa
# ter uma linha que *comece* com `PR: <link do PR>` ou com `Dados de retomada:`. Só no início
# da linha, depois de marcas de Markdown: um relatório de revisão que cite essas palavras no
# meio do texto, ou um link de outro PR, não conta como parada de propósito. A linha não pode
# começar com espaço, nem com `-` colado no texto ou seguido de mais de um espaço, nem com `+`:
# assim uma linha de diff citada num relatório (contexto ` ...`, removida `-...`, adicionada
# `+...`) em geral também não conta. Limite: `- PR: <link>` pode ser item de lista ou a
# remoção de uma linha recuada de um espaço.
# Formas aceitas da linha do PR: `PR:`, `PR aberto:`, `PR #12:` e `Link do PR:`.
STOP_AGENT = "implementer"
STOP_MARKER_RE = re.compile(
    r"^(?:>[ \t]?)*"  # citação
    r"(?:\#{1,6}[ \t]+)?"  # título
    # Item de lista com um espaço só depois do marcador (TAB não: `-<TAB>` é linha removida de
    # um diff); `+` fica de fora (linha adicionada).
    r"(?:(?:[-*]|\d{1,3}[.)]) (?![ \t]))?"
    r"[*_`]*"  # ênfase, crase
    r"(?:dados[ \t]+de[ \t]+retomada[*_`]*[ \t]*:"
    r"|(?:link[ \t]+do[ \t]+)?pr(?:[ \t]+aberto|[ \t]+\#\d+)?[*_`]*:[*_`]*[ \t]*"
    r"(?:\[[^\]\n]*\]\()?<?`?https://github\.com/[\w.-]+/[\w.-]+/pull/\d+(?![\w/]))",
    re.IGNORECASE | re.MULTILINE,
)
# Quantas vezes, no máximo, o hook pede que o mesmo agente continue no mesmo HEAD. Uma só não
# basta: o agente pode parar depois do /security-review e de novo depois do /code-review. A
# conta recomeça a cada commit novo (ex.: rodada de correção) e a cada parada de propósito
# (com a linha `PR:` ou `Dados de retomada:`), que encerra o turno; a retomada com
# `SendMessage` depois dela começa com a conta zerada (ADR-0015).
STOP_MAX_BLOCKS = 3
AGENT_ID_RE = re.compile(r"[\w-]{1,128}", re.ASCII)  # sempre com fullmatch
STOP_REASON = (
    "Hook de parada do implementer (.claude/hooks/review_gate.py, ADR-0011): você ia encerrar "
    "sem uma linha começando com `PR: <link>` nem com `Dados de retomada:`. Se acabou de rodar "
    "uma revisão (ex.: /security-review), o relatório dela não encerra a sua tarefa: siga "
    'para o próximo passo de "Antes do PR" em .claude/agents/implementer.md (próxima revisão, '
    "correções, push, PR, Slack e Linear). Se o PR já está aberto, não abra outro: termine o "
    "que estava fazendo e encerre com a linha `PR: <link>`. Se está parando de propósito "
    '("Pare e pergunte"), encerre de novo com a pergunta e a linha `Dados de retomada: ...`.'
)

CANONICAL = (
    "GH_TOKEN=$(gh auth token --user <conta>) gh pr create --title ... --body-file <arquivo>"
)


# --- git ---------------------------------------------------------------------------------


class GitError(Exception):
    pass


def git(cwd: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, check=False
        )
    except OSError as exc:  # ex.: cwd que não existe mais, git fora do PATH
        raise GitError(str(exc)) from exc
    if result.returncode != 0:
        raise GitError(result.stderr.strip() or f"git {' '.join(args)} falhou")
    return result.stdout.strip()


def resolve(cwd: Path, ref: str) -> str | None:
    try:
        return git(cwd, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    except GitError:
        return None


def abbrev(cwd: Path, ref: str) -> str | None:
    try:
        return git(cwd, "rev-parse", "--abbrev-ref", ref)
    except GitError:
        return None


def state_dir(cwd: Path) -> Path:
    common = Path(git(cwd, "rev-parse", "--git-common-dir"))
    return (common if common.is_absolute() else cwd / common) / "be-my-ears"


def markers_dir(cwd: Path, sha: str) -> Path:
    return state_dir(cwd) / "reviews" / sha


def is_plain_doc(path: str) -> bool:
    parts = [part.lower() for part in Path(path).parts]
    return (
        path.endswith(".md")
        and not AGENT_DIRS.intersection(parts)
        and parts[-1] not in AGENT_FILES
        and "/".join(parts) not in AGENT_PATHS
    )


def required_reviews(cwd: Path) -> list[str]:
    """Só /code-review quando o diff contra a base tem apenas Markdown de documentação."""
    for base in BASES:
        if resolve(cwd, base) is None:
            continue
        # quotePath=false: nomes com acento (ex.: decisões.md) saem sem aspas nem escapes.
        diff = ("-c", "core.quotePath=false", "diff", "--name-only", "--no-renames")
        try:
            files = git(cwd, *diff, f"{base}...HEAD").splitlines()
        except GitError:  # ex.: clone raso sem merge base; na dúvida, exige os dois skills
            break
        if files and all(is_plain_doc(f) for f in files):
            return ["code-review"]
        break
    return list(REVIEWS)


# --- entrada do hook ---------------------------------------------------------------------


def read_input() -> dict[str, object]:
    try:
        data: object = json.load(sys.stdin)
    except ValueError:
        return {}
    return cast("dict[str, object]", data) if isinstance(data, dict) else {}


def field(data: dict[str, object], *keys: str) -> str:
    """data[k1][k2]... como string, ou "" se faltar algo."""
    value: object = data
    for key in keys:
        value = cast("dict[str, object]", value).get(key) if isinstance(value, dict) else None
    return value if isinstance(value, str) else ""


def event_cwd(data: dict[str, object]) -> Path:
    return Path(field(data, "cwd") or ".")


# --- record ------------------------------------------------------------------------------


def review_in_event(data: dict[str, object]) -> tuple[str, str] | None:
    """(revisão, argumentos) se o evento for /code-review ou /security-review."""
    if field(data, "hook_event_name") == "UserPromptSubmit":
        match = SLASH_RE.match(field(data, "prompt"))
        return (match.group(1), match.group(2)) if match else None
    name = field(data, "tool_input", "skill").lstrip("/").rsplit(":", 1)[-1]
    return (name, field(data, "tool_input", "args")) if name in REVIEWS else None


def current_branch(cwd: Path) -> str | None:
    """Nome da branch do HEAD. Sem `--short`, que vira `heads/<nome>` se uma tag tiver o
    mesmo nome."""
    try:
        ref = git(cwd, "symbolic-ref", "--quiet", "HEAD")
    except GitError:
        return None
    prefix = "refs/heads/"
    return ref[len(prefix) :] if ref.startswith(prefix) else None


def reviews_head(args: str, cwd: Path) -> bool:
    """A revisão cobre o HEAD? Sim quando os argumentos são só nível e flags, ou quando o
    único alvo é o nome da branch em que o HEAD está e a cópia publicada dela
    (`origin/<branch>`) não existe ou também está no HEAD: assim tanto faz se o skill lê a
    branch local ou a publicada. Outro alvo (número de PR, outra branch, intervalo, SHA,
    texto livre) não conta."""
    words = args.split()
    targets = [
        word
        for i, word in enumerate(words)
        if not (
            word.startswith("-")
            or word in REVIEW_LEVELS
            or (i > 0 and words[i - 1] == "--max-findings")
        )
    ]
    if not targets:
        return True
    branch = current_branch(cwd)
    if len(targets) != 1 or targets[0] != branch:
        return False
    head = resolve(cwd, "HEAD")
    # O nome precisa levar ao HEAD também para quem o lê sem `refs/heads/` (o git prefere uma
    # tag de mesmo nome à branch).
    if resolve(cwd, branch) != head:
        return False
    published = resolve(cwd, f"refs/remotes/origin/{branch}")
    return published is None or published == head


def cmd_record() -> int:
    data = read_input()
    found = review_in_event(data)
    if found is None:
        return 0
    cwd = event_cwd(data)
    if not reviews_head(found[1], cwd):
        return 0
    try:
        target = markers_dir(cwd, git(cwd, "rev-parse", "HEAD"))
    except GitError:
        return 0
    target.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (target / found[0]).write_text(f"{stamp} {field(data, 'hook_event_name')}\n")
    return 0


# --- gate --------------------------------------------------------------------------------


def looks_like_pr_creation(command: str) -> bool:
    """Detecção ampla e sem regex complexo: palavras `gh … pr … create|new` próximas, ou
    `gh … api` escrevendo em .../pulls ou com createPullRequest. Aspas e barras invertidas
    são ignoradas."""
    # Aspas e barras somem (`"g"h` e `g\h` viram `gh`, como no shell); operadores separam.
    plain = re.sub(r"[\"'\\]", "", command)
    words = re.sub(r"[;&|(){}<>$=`]", " ", plain).split()
    for i, word in enumerate(words):
        if word.rsplit("/", 1)[-1].lower() != "gh":  # macOS acha `GH` também
            continue
        after = words[i + 1 : i + 12]
        if "pr" in after:
            # subcomando = primeira palavra depois de `pr` que não é flag nem dono/repo
            rest = after[after.index("pr") + 1 :]
            sub = next((w for w in rest if not w.startswith("-") and "/" not in w), "")
            if sub in ("create", "new"):
                return True
        if "api" in after and (
            "createpullrequest" in plain.lower()
            or (PULLS_ENDPOINT_RE.search(plain) and API_WRITE_RE.search(plain))
        ):
            return True
    return False


class PrCommand:
    """Argumentos da forma canônica de `gh pr create`."""

    def __init__(self) -> None:
        self.body_files: list[str] = []


def parse_canonical(command: str) -> PrCommand | str:
    """PrCommand se o comando estiver na forma canônica; senão, o motivo da recusa."""
    if "\n" in command or "\r" in command:
        # Uma quebra de linha separa comandos no shell; o PR precisa estar sozinho.
        return "escreva o comando de criar o PR numa linha só (o corpo vai em --body-file)."
    lexer = shlex.shlex(
        TOKEN_PREFIX_RE.sub("", command, count=1), posix=True, punctuation_chars=True
    )
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError:
        return "não consegui ler o comando (aspas sem fechar?)."
    if any(t and set(t) <= SHELL_OPERATORS for t in tokens):
        return "crie o PR num comando isolado, sem ;, &&, |, redirecionamentos ou subshell."
    if tokens[:3] not in (["gh", "pr", "create"], ["gh", "pr", "new"]):
        return "chame o gh diretamente, sem prefixos nem flags antes de `pr create`."
    if any(EXPANSION_CHARS.intersection(t) for t in tokens):
        return "sem expansão de shell ($, crase, chaves, curingas, ~) nos argumentos."
    parsed = PrCommand()
    args = iter(tokens[3:])
    for token in args:
        flag, eq, value = token.partition("=") if token.startswith("--") else (token, "", "")
        if flag in SWITCH_FLAGS and not eq:
            continue
        if flag not in VALUE_FLAGS:
            accepted = ", ".join(sorted(f for f in VALUE_FLAGS | SWITCH_FLAGS if f[:2] == "--"))
            return f"`{token}` não é aceito pelo portão. Flags aceitas: {accepted}."
        value = value if eq else next(args, "")
        if flag in ("--base", "-B") and value != "main":
            return "o portão só aceita PRs contra main (--base main)."
        if flag in ("--body-file", "-F"):
            parsed.body_files.append(value)
    return parsed


def mentions_review(body: str, review: str) -> bool:
    r"""O corpo cita a revisão como palavra inteira (`code-review` não conta em `code-reviewer`).

    Só letras (inclusive acentuadas), dígitos e hífen colam na palavra: `_code-review_`
    (itálico) conta, `code-reviewé` não. `[^\W_]` é "caractere de palavra, menos o `_`".
    """
    pattern = rf"(?<![^\W_])(?<!-){re.escape(review)}(?![^\W_])(?!-)"
    return re.search(pattern, body, re.IGNORECASE) is not None


def body_text(pr: PrCommand, cwd: Path) -> tuple[str, str | None]:
    """(texto do corpo do PR, problema ao lê-lo ou None)."""
    if len(pr.body_files) != 1:
        return "", "passe o corpo uma única vez, com --body-file <arquivo>."
    raw = pr.body_files[0]
    if raw == "-":
        return "", "use --body-file com um caminho de arquivo (stdin não é verificável)."
    path = Path(raw) if Path(raw).is_absolute() else cwd / raw
    if not path.exists():
        return "", f"não consegui ler o arquivo do corpo: {raw} não existe."
    if not path.is_file():  # FIFO ou dispositivo travariam a leitura
        return "", f"o corpo do PR precisa ser um arquivo comum: {raw}"
    try:
        with path.open(errors="replace") as f:
            return f.read(MAX_BODY_CHARS), None
    except OSError:
        return "", f"não consegui ler o arquivo do corpo: {raw}"


def branch_problems(cwd: Path, sha: str) -> list[str]:
    """O branch publicado precisa estar no commit revisado."""
    branch = current_branch(cwd)
    if branch is None:
        return ["HEAD destacado: crie o PR a partir de um branch."]
    for ref in (f"refs/remotes/origin/{branch}", "@{push}"):
        if ref == "@{push}" and abbrev(cwd, ref) in BASES:
            continue  # branch criado a partir de origin/main herda esse destino
        remote = resolve(cwd, ref)
        if remote is not None and remote != sha:
            return [
                f"{ref} está em {remote[:12]}, mas as revisões valem para o HEAD ({sha[:12]}). "
                "Faça push do HEAD (num comando separado) antes de abrir o PR."
            ]
    return []


def gate_problems(command: str, cwd: Path) -> list[str]:
    if not looks_like_pr_creation(command):
        return []
    pr = parse_canonical(command)
    if isinstance(pr, str):
        return [
            pr,
            f"Forma aceita: {CANONICAL}",
            "Se o comando só menciona `gh pr create` num texto, ponha o texto num arquivo.",
        ]
    sha = git(cwd, "rev-parse", "HEAD")
    required = required_reviews(cwd)
    problems = branch_problems(cwd, sha)
    done = markers_dir(cwd, sha)
    missing = [r for r in required if not (done / r).is_file()]
    if missing:
        listed = " e ".join(f"/{r}" for r in missing)
        problems.append(f"falta rodar {listed} no HEAD atual ({sha[:12]}).")
    body, unreadable = body_text(pr, cwd)
    if unreadable:
        problems.append(unreadable)
    else:
        absent = [r for r in required if not mentions_review(body, r)]
        if absent:
            listed = " e ".join(f"/{r}" for r in absent)
            problems.append(
                f"o corpo do PR precisa resumir os achados de {listed}. O hook só confere que "
                "cada revisão é citada pelo nome exato, como palavra inteira (ex.: /code-review; "
                "code-reviewer não conta)."
            )
    return problems


def cmd_gate() -> int:
    try:
        data = read_input()
        problems = gate_problems(field(data, "tool_input", "command"), event_cwd(data))
    except Exception as exc:  # falha fechada: erro inesperado bloqueia
        problems = [f"erro inesperado no hook ({type(exc).__name__}: {exc})."]
    if not problems:
        return 0
    lines = ["Criação de PR bloqueada pelo portão de revisão (.claude/hooks/review_gate.py):"]
    lines += [f"- {p}" for p in problems]
    print("\n".join(lines), file=sys.stderr)
    return 2


# --- stop --------------------------------------------------------------------------------


def stop_counter(data: dict[str, object]) -> Path | None:
    """Arquivo que conta os pedidos deste agente no HEAD atual, ou None sem `agent_id` válido
    ou fora de um repositório git."""
    agent_id = field(data, "agent_id")
    if not AGENT_ID_RE.fullmatch(agent_id):  # fullmatch: `$` aceitaria um `\n` no fim
        return None
    cwd = event_cwd(data)
    try:
        return state_dir(cwd) / "stops" / agent_id / git(cwd, "rev-parse", "HEAD")
    except GitError:
        return None


def take_stop_block(data: dict[str, object]) -> bool:
    """Conta mais um pedido para este agente no HEAD atual; False se o limite já foi atingido.

    Sem `agent_id` válido ou fora de um repositório git, não há onde contar: vale o
    `stop_hook_active` (um pedido só, enquanto o agente não tiver continuado por um hook)."""
    counter = stop_counter(data)
    if counter is None:
        return data.get("stop_hook_active") is False
    try:
        used = int(counter.read_text().strip() or 0)
    except (OSError, ValueError):
        used = 0
    if used >= STOP_MAX_BLOCKS:
        return False
    counter.parent.mkdir(parents=True, exist_ok=True)
    counter.write_text(f"{used + 1}\n")
    return True


def stop_block_reason(data: dict[str, object]) -> str | None:
    """Motivo para o `implementer` continuar, ou None se ele pode encerrar."""
    if field(data, "hook_event_name") != "SubagentStop":
        return None
    if field(data, "agent_type") != STOP_AGENT:
        return None
    message = data.get("last_assistant_message")
    if not isinstance(message, str):
        return None  # campo ausente (outra versão do Claude Code): falha aberta, ADR-0011
    if STOP_MARKER_RE.search(message):
        # Parada de propósito: o turno acaba aqui. Zera a conta para a retomada com
        # `SendMessage` no mesmo commit começar do zero.
        counter = stop_counter(data)
        if counter is not None:
            counter.unlink(missing_ok=True)
        return None
    return STOP_REASON if take_stop_block(data) else None


def cmd_stop() -> int:
    """Falha aberta: um erro aqui deixa o agente encerrar, em vez de prendê-lo."""
    try:
        reason = stop_block_reason(read_input())
    except Exception:
        return 0
    if reason is not None:
        print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
    return 0


def cmd_status() -> int:
    cwd = Path.cwd()
    try:
        sha = git(cwd, "rev-parse", "HEAD")
        done = markers_dir(cwd, sha)
        required = required_reviews(cwd)
    except GitError as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 1
    print(f"HEAD: {sha}")
    for review in required:
        print(f"/{review}: {'ok' if (done / review).is_file() else 'FALTA'}")
    return 0


def main(argv: list[str]) -> int:
    commands = {"record": cmd_record, "gate": cmd_gate, "stop": cmd_stop, "status": cmd_status}
    if len(argv) != 2 or argv[1] not in commands:
        print(f"uso: {Path(argv[0]).name} {{{'|'.join(commands)}}}", file=sys.stderr)
        return 1
    return commands[argv[1]]()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
