"""Testes do portão de revisão (.claude/hooks/review_gate.py).

Cada teste cria um repositório git temporário e chama o hook como o Claude Code chama:
JSON no stdin, código de saída 2 para bloquear.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / ".claude" / "hooks" / "review_gate.py"
# O hook roda com o python3 do sistema (3.9+). O CI define HOOK_PYTHON para testar no 3.9.
HOOK_PYTHON = os.environ.get("HOOK_PYTHON") or sys.executable

SUMMARY = "Resumo /code-review: nada. Resumo /security-review: nada."
PR = "gh pr create --title t --body-file body.md"
PR_AS_AGENT = f"GH_TOKEN=$(gh auth token --user bot) {PR}"


# --- infraestrutura ----------------------------------------------------------------------


# Git isolado da configuração de quem roda os testes (global e do sistema).
GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}


def run_git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, env=GIT_ENV, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo: Path, name: str) -> None:
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(f"{name}\n")
    run_git(repo, "add", name)
    run_git(repo, "commit", "-q", "-m", f"add {name}")


def hook(mode: str, payload: dict[str, object], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [HOOK_PYTHON, str(HOOK), mode],
        input=json.dumps({"cwd": str(cwd), **payload}),
        env=GIT_ENV,
        capture_output=True,
        text=True,
        check=False,
    )


def gate(repo: Path, command: str) -> subprocess.CompletedProcess[str]:
    return hook("gate", {"hook_event_name": "PreToolUse", "tool_input": {"command": command}}, repo)


def record(repo: Path, skill: str, args: str = "") -> None:
    payload: dict[str, object] = {
        "hook_event_name": "PostToolUse",
        "tool_name": "Skill",
        "tool_input": {"skill": skill, "args": args},
    }
    assert hook("record", payload, repo).returncode == 0


def record_prompt(repo: Path, prompt: str) -> None:
    payload: dict[str, object] = {"hook_event_name": "UserPromptSubmit", "prompt": prompt}
    assert hook("record", payload, repo).returncode == 0


def review_all(repo: Path) -> Path:
    record(repo, "code-review")
    record(repo, "security-review")
    return repo


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Branch `feature` saindo de `main`, com o corpo do PR pronto em body.md (não commitado)."""
    run_git(tmp_path, "init", "-q", "-b", "main")
    commit(tmp_path, "README.md")
    run_git(tmp_path, "checkout", "-q", "-b", "feature")
    (tmp_path / "body.md").write_text(SUMMARY)
    return tmp_path


@pytest.fixture
def code_repo(repo: Path) -> Path:
    commit(repo, "src/app.py")
    return repo


# --- o caminho feliz ---------------------------------------------------------------------


def test_allows_canonical_pr_after_both_reviews(code_repo: Path) -> None:
    review_all(code_repo)
    assert gate(code_repo, PR).returncode == 0
    assert gate(code_repo, PR_AS_AGENT).returncode == 0
    assert gate(code_repo, f"{PR} --draft --base main --label m0").returncode == 0


def test_ignores_unrelated_commands(code_repo: Path) -> None:
    for command in ("git status", "gh pr view 1", "gh pr list --label new", "gh api user"):
        assert gate(code_repo, command).returncode == 0, command


# --- revisões ----------------------------------------------------------------------------


def test_blocks_without_reviews_and_says_what_is_missing(code_repo: Path) -> None:
    result = gate(code_repo, PR)
    assert result.returncode == 2
    assert "falta rodar /code-review e /security-review" in result.stderr


def test_new_commit_invalidates_reviews(code_repo: Path) -> None:
    review_all(code_repo)
    commit(code_repo, "src/other.py")
    assert gate(code_repo, PR).returncode == 2


def test_docs_only_diff_skips_security_review(repo: Path) -> None:
    commit(repo, "docs/guide.md")
    record(repo, "code-review")
    (repo / "body.md").write_text("Resumo /code-review: nada.")
    assert gate(repo, PR).returncode == 0


@pytest.mark.parametrize(
    "path",
    [
        ".claude/agents/x.md",
        "CLAUDE.md",
        "claude.md",
        "sub/AGENTS.md",
        "p/skills/SKILL.md",
        "docs/fluxo-agentes.md",
        "docs/avisos-slack.md",
    ],
)
def test_agent_config_markdown_needs_security_review(repo: Path, path: str) -> None:
    commit(repo, path)
    record(repo, "code-review")
    result = gate(repo, PR)
    assert result.returncode == 2
    assert "falta rodar /security-review" in result.stderr


# --- corpo do PR -------------------------------------------------------------------------


def test_body_must_summarize_both_reviews(code_repo: Path) -> None:
    review_all(code_repo)
    (code_repo / "body.md").write_text("sem resumo")
    result = gate(code_repo, PR)
    assert result.returncode == 2
    assert "precisa resumir" in result.stderr


def test_code_reviewer_does_not_count_as_code_review(code_repo: Path) -> None:
    review_all(code_repo)
    (code_repo / "body.md").write_text("Resumo /security-review: nada. code-reviewer: aprovar.")
    result = gate(code_repo, PR)
    assert result.returncode == 2
    assert "/code-review" in result.stderr


def test_body_with_all_three_reviews_passes(code_repo: Path) -> None:
    review_all(code_repo)
    (code_repo / "body.md").write_text(f"{SUMMARY} Agente `code-reviewer`: aprovar.")
    assert gate(code_repo, PR).returncode == 0


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("/code-review: nada", True),
        ("`/code-review`", True),
        ("_code-review_", True),
        ("Code-Review", True),
        ("[/code-review](x)", True),
        ("code-reviewer", False),
        ("code-reviews", False),
        ("code-review-high", False),
        ("pre-code-review", False),
        ("code-reviewé", False),
        ("ácode-review", False),
        ("code-review2", False),
        ("(code-review)", True),
    ],
)
def test_code_review_mention_is_a_whole_word(code_repo: Path, text: str, expected: bool) -> None:
    review_all(code_repo)
    (code_repo / "body.md").write_text(f"Resumo {text}. /security-review: nada.")
    assert (gate(code_repo, PR).returncode == 0) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("/security-review: nada", True),
        ("_security-review_", True),
        ("security-reviewer", False),
        ("security-reviews", False),
        ("security-reviewé", False),
    ],
)
def test_security_review_mention_is_a_whole_word(
    code_repo: Path, text: str, expected: bool
) -> None:
    review_all(code_repo)
    (code_repo / "body.md").write_text(f"Resumo /code-review: nada. {text}.")
    assert (gate(code_repo, PR).returncode == 0) is expected


def test_missing_mention_message_explains_whole_word(code_repo: Path) -> None:
    review_all(code_repo)
    (code_repo / "body.md").write_text("Resumo /security-review: nada. code-reviewer: aprovar.")
    result = gate(code_repo, PR)
    assert result.returncode == 2
    assert "palavra inteira" in result.stderr


def test_summary_in_title_does_not_count(code_repo: Path) -> None:
    review_all(code_repo)
    (code_repo / "body.md").write_text("x")
    command = 'gh pr create --title "code-review security-review" --body-file body.md'
    assert gate(code_repo, command).returncode == 2


def test_inline_body_is_refused(code_repo: Path) -> None:
    review_all(code_repo)
    result = gate(code_repo, f"gh pr create --title t --body {json.dumps(SUMMARY)}")
    assert result.returncode == 2
    assert "não é aceito" in result.stderr


@pytest.mark.parametrize(
    ("args", "reason"),
    [
        ("--body-file nao-existe.md", "não consegui ler"),
        ("--body-file -", "stdin"),
        ("--body-file body.md -F body.md", "uma única vez"),
        ("", "uma única vez"),
    ],
)
def test_unverifiable_body_is_blocked(code_repo: Path, args: str, reason: str) -> None:
    review_all(code_repo)
    result = gate(code_repo, f"gh pr create --title t {args}")
    assert result.returncode == 2
    assert reason in result.stderr


# --- só a forma canônica passa -----------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        f"git push && {PR}",
        f"cd .. && {PR}",
        f"{PR}; echo ok",
        f"{PR} < body.md",
        f"if {PR}; then echo ok; fi",
        f"bash -c '{PR}'",
        f"sudo {PR}",
        f"env X=1 {PR}",
        f"/usr/bin/{PR}",
        "gh -R o/r pr create --title t --body-file body.md",
        "gh pr -R o/r create --title t --body-file body.md",
        f"{PR} --head other",
        f"{PR} --repo o/r",
        f"{PR} --base release",
        f"{PR} --fill",
        f"{PR} -dH other",
        f'{PR} --title "$(git commit -am x)"',
        'gh pr create --title t --body "$(cat body.md)"',
        f"{PR}\ngit push --force",
        "gh api -X POST repos/o/r/pulls -f head=feature -f body=x",
        "gh api graphql -f query='mutation { createPullRequest(input: {}) { x } }'",
    ],
)
def test_non_canonical_creation_is_blocked(code_repo: Path, command: str) -> None:
    review_all(code_repo)
    result = gate(code_repo, command)
    assert result.returncode == 2, command
    assert "Forma aceita" in result.stderr


@pytest.mark.parametrize("trailing", ["--title\nreboot", "--label\rreboot"])
def test_newline_cannot_smuggle_a_second_command(code_repo: Path, trailing: str) -> None:
    review_all(code_repo)
    result = gate(code_repo, f"{PR} {trailing}")
    assert result.returncode == 2
    assert "numa linha só" in result.stderr


def test_empty_values_are_accepted(code_repo: Path) -> None:
    review_all(code_repo)
    assert gate(code_repo, 'gh pr create --title t --label "" --body-file body.md').returncode == 0


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --title t \\\n  --body-file body.md",
        "gh pr create --title t --body-file body.md --label x\\\\\npython3 -m http.server",
    ],
)
def test_any_newline_is_refused(code_repo: Path, command: str) -> None:
    review_all(code_repo)
    assert gate(code_repo, command).returncode == 2


@pytest.mark.parametrize(
    "args",
    [
        "--title {T,--head=other} --body-file body.md",
        "--title t --label * --body-file body.md",
        "--title t --body-file ~/body.md",
        "--title 'custo [x]' --body-file body.md",
    ],
)
def test_shell_expansion_is_refused(code_repo: Path, args: str) -> None:
    review_all(code_repo)
    result = gate(code_repo, f"gh pr create {args}")
    assert result.returncode == 2
    assert "expansão de shell" in result.stderr


@pytest.mark.parametrize(
    "command",
    [
        "gh api repos/o/r/pulls '-f' head=x '-f' base=main",
        'gh api repos/o/r/pu"l"ls -f head=x -f base=main',
        'gh api graphql -f query="mutation{createPull""Request(x)}"',
    ],
)
def test_quotes_do_not_hide_api_creation(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 2


def test_body_file_must_be_a_regular_file(code_repo: Path) -> None:
    review_all(code_repo)
    os.mkfifo(code_repo / "pipe.md")
    result = gate(code_repo, "gh pr create --title t --body-file pipe.md")
    assert result.returncode == 2
    assert "arquivo comum" in result.stderr


@pytest.mark.parametrize(
    "command",
    ["gh api repos/o/r/pulls", "gh api repos/o/r/pulls?state=open", "gh api repos/o/r/pulls/1"],
)
def test_read_only_pulls_api_is_not_blocked(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 0


@pytest.mark.parametrize(
    "endpoint", ["repos/o/r/pulls", '"repos/o/r/pulls?x=1"', "repos/o/r/pulls/"]
)
def test_api_post_to_pulls_is_blocked(code_repo: Path, endpoint: str) -> None:
    review_all(code_repo)
    assert gate(code_repo, f"gh api -X POST {endpoint} -f head=feature").returncode == 2
    assert gate(code_repo, f"gh api {endpoint} -f head=feature -f base=main").returncode == 2


def test_accented_docs_file_still_skips_security_review(repo: Path) -> None:
    commit(repo, "docs/decisões.md")
    record(repo, "code-review")
    (repo / "body.md").write_text("Resumo /code-review: nada.")
    assert gate(repo, PR).returncode == 0


@pytest.mark.parametrize("command", [f"\\{PR}", 'gh "pr" create --title t --body-file body.md'])
def test_quoted_or_escaped_forms_are_still_checked(code_repo: Path, command: str) -> None:
    # O shell os executa exatamente como a forma canônica, então passam pelas mesmas regras.
    assert gate(code_repo, command).returncode == 2
    review_all(code_repo)
    assert gate(code_repo, command).returncode == 0


def test_mentions_in_text_are_blocked_with_a_hint(code_repo: Path) -> None:
    result = gate(code_repo, 'git commit -m "explica o gh pr create"')
    assert result.returncode == 2
    assert "ponha o texto num arquivo" in result.stderr


def test_detection_is_fast_on_large_input(code_repo: Path) -> None:
    command = ("gh pr list -R a/b " * 2000) + 'echo "x' + "\\'" * 2000
    start = time.monotonic()
    assert gate(code_repo, command).returncode == 0
    assert time.monotonic() - start < 5


@pytest.mark.parametrize(
    "command",
    [
        "g\\h pr create --title t --body-file body.md",
        "GH pr create --title t --body-file body.md",
        '"g"h pr create --title t --body-file body.md',
        "gh pr cr''eate --title t --body-file body.md",
        "gh api -X POST repos/o/r/pulls|cat",
        "gh api -X POST repos/o/r/pulls;echo",
    ],
)
def test_split_words_and_glued_operators_are_detected(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 2


# --- branch publicado --------------------------------------------------------------------


def test_pushed_branch_must_match_head(code_repo: Path) -> None:
    review_all(code_repo)
    run_git(code_repo, "update-ref", "refs/remotes/origin/feature", "main")
    result = gate(code_repo, PR)
    assert result.returncode == 2
    assert "Faça push" in result.stderr


def test_upstream_inherited_from_base_does_not_block(code_repo: Path) -> None:
    review_all(code_repo)
    run_git(code_repo, "remote", "add", "origin", str(code_repo))
    run_git(code_repo, "update-ref", "refs/remotes/origin/main", "main")
    run_git(code_repo, "update-ref", "refs/remotes/origin/feature", "HEAD")
    run_git(code_repo, "config", "branch.feature.remote", "origin")
    run_git(code_repo, "config", "branch.feature.merge", "refs/heads/main")
    # Com push.default=upstream, @{push} aponta para origin/main (a base): deve ser ignorado.
    run_git(code_repo, "config", "push.default", "upstream")
    assert gate(code_repo, PR).returncode == 0


# --- registro das revisões ---------------------------------------------------------------


def test_plugin_prefixed_skill_and_typed_command_record(code_repo: Path) -> None:
    record(code_repo, "plugin:code-review")
    record_prompt(code_repo, "/security-review high")
    assert gate(code_repo, PR).returncode == 0


@pytest.mark.parametrize(
    "args", ["42", "main..HEAD", "outra-branch", "foque no hook", "ultra", "feature main", "main"]
)
def test_review_with_explicit_target_is_not_recorded(code_repo: Path, args: str) -> None:
    record(code_repo, "code-review", args)
    record(code_repo, "security-review")
    assert gate(code_repo, PR).returncode == 2


@pytest.mark.parametrize("args", ["feature", "high feature", "feature --max-findings 5"])
def test_review_with_current_branch_as_target_is_recorded(code_repo: Path, args: str) -> None:
    record(code_repo, "code-review", args)
    record_prompt(code_repo, f"/security-review {args}")
    assert gate(code_repo, PR).returncode == 0


def test_branch_target_does_not_count_when_head_is_elsewhere(code_repo: Path) -> None:
    run_git(code_repo, "checkout", "-q", "--detach")
    record(code_repo, "code-review", "feature")
    run_git(code_repo, "checkout", "-q", "feature")
    record(code_repo, "security-review")
    assert gate(code_repo, PR).returncode == 2


def test_branch_target_does_not_count_when_published_branch_is_behind(code_repo: Path) -> None:
    run_git(code_repo, "update-ref", "refs/remotes/origin/feature", "HEAD~1")
    record(code_repo, "code-review", "feature")
    record(code_repo, "security-review")
    assert gate(code_repo, PR).returncode == 2


def test_branch_target_counts_when_published_branch_is_at_head(code_repo: Path) -> None:
    run_git(code_repo, "update-ref", "refs/remotes/origin/feature", "HEAD")
    record(code_repo, "code-review", "feature")
    record(code_repo, "security-review")
    assert gate(code_repo, PR).returncode == 0


def test_record_ignores_missing_cwd(tmp_path: Path) -> None:
    payload: dict[str, object] = {
        "hook_event_name": "PostToolUse",
        "tool_input": {"skill": "code-review", "args": "feature"},
    }
    result = hook("record", payload, tmp_path / "nao-existe")
    assert result.returncode == 0
    assert result.stderr == ""


def test_branch_target_counts_when_a_same_name_tag_is_at_head(code_repo: Path) -> None:
    run_git(code_repo, "tag", "feature", "HEAD")
    record(code_repo, "code-review", "feature")
    record(code_repo, "security-review")
    assert gate(code_repo, PR).returncode == 0


def test_branch_target_does_not_count_when_a_same_name_tag_is_elsewhere(code_repo: Path) -> None:
    # `feature` sem refs/heads/ leva à tag (em main): o skill revisaria outro commit.
    run_git(code_repo, "tag", "feature", "main")
    record(code_repo, "code-review", "feature")
    record(code_repo, "security-review")
    assert gate(code_repo, PR).returncode == 2


def test_gate_reads_branch_name_even_with_a_same_name_tag(code_repo: Path) -> None:
    # Com uma tag `feature`, `symbolic-ref --short` daria `heads/feature` e o gate olharia
    # `origin/heads/feature`, que não existe, deixando passar a branch publicada atrasada.
    review_all(code_repo)
    run_git(code_repo, "tag", "feature", "HEAD")
    run_git(code_repo, "update-ref", "refs/remotes/origin/feature", "main")
    result = gate(code_repo, PR)
    assert result.returncode == 2
    assert "refs/remotes/origin/feature está em" in result.stderr


def test_detached_head_is_blocked(code_repo: Path) -> None:
    review_all(code_repo)
    run_git(code_repo, "checkout", "-q", "--detach")
    result = gate(code_repo, PR)
    assert result.returncode == 2
    assert "HEAD destacado" in result.stderr


def test_review_with_level_and_flags_is_recorded(code_repo: Path) -> None:
    record(code_repo, "code-review", "high --max-findings 5 --fix")
    record(code_repo, "security-review")
    assert gate(code_repo, PR).returncode == 0


@pytest.mark.parametrize("prompt", ["/code-review-lite", "por favor /code-review"])
def test_lookalike_prompts_are_not_recorded(code_repo: Path, prompt: str) -> None:
    record_prompt(code_repo, prompt)
    record(code_repo, "security-review")
    assert gate(code_repo, PR).returncode == 2


def test_unrelated_skill_does_not_record(code_repo: Path) -> None:
    record(code_repo, "simplify")
    record(code_repo, "security-review")
    assert gate(code_repo, PR).returncode == 2


# --- parada do implementer (subcomando stop) -----------------------------------------------

PR_LINK = "https://github.com/dono/repo/pull/12"


def stop(
    message: str | None,
    *,
    agent: str = "implementer",
    active: object = False,
    agent_id: str | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Sem agent_id, o hook não conta e usa o stop_hook_active (um pedido só)."""
    payload: dict[str, object] = {
        "hook_event_name": "SubagentStop",
        "agent_type": agent,
        "stop_hook_active": active,
    }
    if message is not None:
        payload["last_assistant_message"] = message
    if agent_id is not None:
        payload["agent_id"] = agent_id
    return hook("stop", payload, cwd or Path.cwd())


def blocks(result: subprocess.CompletedProcess[str]) -> bool:
    assert result.returncode == 0
    if not result.stdout.strip():
        return False
    output = json.loads(result.stdout)
    assert output["decision"] == "block"
    assert "Antes do PR" in output["reason"]
    return True


@pytest.mark.parametrize(
    "message",
    [
        "## Security Review\n\nNenhuma vulnerabilidade encontrada.",
        "",
        "Veja https://github.com/dono/repo/pulls",
        # Relatório que cita as palavras ou outro PR no meio do texto não é parada de propósito.
        'O diff pede as palavras "Dados de retomada" na mensagem final.',
        f"Como no {PR_LINK}, nada encontrado.",
        "+de correção. Escreva os dados com as palavras Dados de retomada",
        "PR: sem link",
        # Sem os dois-pontos, não é a linha que o implementer.md pede.
        "## DADOS DE RETOMADA\n- branch x",
        "Dados de retomada sem dois-pontos",
        # Linhas de diff citadas num relatório (contexto e removida).
        " Dados de retomada: branch x, SHA abc.",
        f"-PR: {PR_LINK}",
        f"--- PR: {PR_LINK}",
        f" - PR: {PR_LINK}",
        "-Dados de retomada: nenhum",
        f"+ PR: {PR_LINK}",
        f"+PR: {PR_LINK}",
        "-  Dados de retomada: x",
        f"-\tPR: {PR_LINK}",
        "-\tDados de retomada: x",
        "PR: https://github.com/dono/repo/pull/3abc",
        "PR: https://github.com/dono/repo/pull/3/files",
    ],
)
def test_implementer_stopping_without_marker_line_is_asked_to_continue(message: str) -> None:
    assert blocks(stop(message))


@pytest.mark.parametrize(
    "message",
    [
        f"PR: {PR_LINK}",
        f"Resumo.\n\n**PR:** <{PR_LINK}>",
        f"- pr: {PR_LINK}",
        f"PR: [#12]({PR_LINK})",
        f"`PR: {PR_LINK}`",
        f"PR: `{PR_LINK}`",
        f"**PR**: {PR_LINK}",
        "`Dados de retomada: nenhum, ainda fora da branch`",
        f"1. PR: {PR_LINK}",
        "Pergunta: A ou B?\n\nDados de retomada: branch agent/bme-1-x, SHA abc123.",
        "## DADOS DE RETOMADA: branch x",
        "**Dados de retomada:** branch x",
        "Dados de retomada : branch x",
        f"> PR: {PR_LINK}",
        f"PR aberto: {PR_LINK}",
        f"PR #12: {PR_LINK}",
        f"Link do PR: {PR_LINK}",
        f"**Link do PR:** {PR_LINK}",
        f"### 1. PR: {PR_LINK}",
        "## - Dados de retomada: x",
        f"* PR: {PR_LINK}",
    ],
)
def test_implementer_with_marker_line_may_stop(message: str) -> None:
    assert not blocks(stop(message))


def test_missing_last_message_fails_open() -> None:
    assert not blocks(stop(None))


@pytest.mark.parametrize("active", [True, None, "false"])
def test_without_agent_id_second_stop_always_passes(active: object) -> None:
    assert not blocks(stop("## Security Review", active=active))


def test_counter_allows_a_few_blocks_per_agent_then_lets_it_stop(repo: Path) -> None:
    report = "## Code Review\n\nNada encontrado."
    # stop_hook_active verdadeiro não libera: é o caso da segunda parada (BME-21).
    results = [stop(report, agent_id="a1", active=True, cwd=repo) for _ in range(4)]
    assert [blocks(r) for r in results] == [True, True, True, False]
    assert blocks(stop(report, agent_id="a2", cwd=repo))  # outro agente, outra conta
    head = run_git(repo, "rev-parse", "HEAD")
    stops = Path(run_git(repo, "rev-parse", "--absolute-git-dir")) / "be-my-ears/stops"
    assert (stops / "a1" / head).read_text().strip() == "3"
    # Commit novo (rodada de correção): a conta recomeça.
    commit(repo, "src/fix.py")
    assert blocks(stop(report, agent_id="a1", active=True, cwd=repo))


def test_marker_line_does_not_spend_the_counter(repo: Path) -> None:
    assert not blocks(stop(f"PR: {PR_LINK}", agent_id="a1", cwd=repo))
    assert not (Path(run_git(repo, "rev-parse", "--absolute-git-dir")) / "be-my-ears").exists()


def test_stop_on_purpose_resets_the_counter_for_the_next_turn(repo: Path) -> None:
    # Retomada com SendMessage no mesmo commit (mesmo agent_id): a conta recomeça.
    report = "## Code Review\n\nNada encontrado."
    assert [blocks(stop(report, agent_id="a1", cwd=repo)) for _ in range(4)] == [
        True,
        True,
        True,
        False,
    ]
    assert not blocks(stop("Dados de retomada: branch x, SHA abc.", agent_id="a1", cwd=repo))
    assert blocks(stop(report, agent_id="a1", active=True, cwd=repo))


@pytest.mark.parametrize("agent_id", ["../fora", "a/b", "", "x" * 200, "a1\n", "aé"])
def test_invalid_agent_id_falls_back_to_stop_hook_active(repo: Path, agent_id: str) -> None:
    assert blocks(stop("relatório", agent_id=agent_id, cwd=repo))
    assert not blocks(stop("relatório", agent_id=agent_id, active=True, cwd=repo))
    assert not (repo.parent / "fora").exists()


def test_outside_git_falls_back_to_stop_hook_active(tmp_path: Path) -> None:
    assert blocks(stop("relatório", agent_id="a1", cwd=tmp_path))
    assert not blocks(stop("relatório", agent_id="a1", active=True, cwd=tmp_path))


@pytest.mark.parametrize(
    "agent", ["code-reviewer", "eval-runner", "", "implementer-x", "plugin:implementer"]
)
def test_other_agents_are_not_held(agent: str) -> None:
    assert not blocks(stop("relatório", agent=agent))


def test_stop_ignores_other_events_and_bad_input() -> None:
    other = hook("stop", {"hook_event_name": "Stop", "agent_type": "implementer"}, Path.cwd())
    assert not blocks(other)
    garbage = subprocess.run(
        [HOOK_PYTHON, str(HOOK), "stop"], input="não é json", capture_output=True, text=True
    )
    assert not blocks(garbage)


def test_settings_wire_stop_hook_only_for_implementer() -> None:
    settings = json.loads((HOOK.parents[1] / "settings.json").read_text())
    entries = settings["hooks"]["SubagentStop"]
    assert [e["matcher"] for e in entries] == ["implementer"]
    assert entries[0]["hooks"][0]["command"].endswith('review_gate.py" stop')


# --- robustez ----------------------------------------------------------------------------


def test_unexpected_error_fails_closed(tmp_path: Path) -> None:
    result = gate(tmp_path / "nao-existe", PR)
    assert result.returncode == 2
    assert "erro inesperado" in result.stderr


def test_status_reports_missing_reviews(code_repo: Path) -> None:
    record(code_repo, "code-review")
    out = subprocess.run(
        [HOOK_PYTHON, str(HOOK), "status"],
        cwd=code_repo,
        env=GIT_ENV,
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    assert "/code-review: ok" in out
    assert "/security-review: FALTA" in out
