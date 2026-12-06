"""Testes do portão de revisão (.claude/hooks/review_gate.py).

Cada teste cria um repositório git temporário e chama o hook como o Claude Code chama:
JSON no stdin, código de saída 2 para bloquear.
"""

from __future__ import annotations

import importlib.util
import itertools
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
GOOD_BODY = "Resumo /code-review: nada. Resumo /security-review: nada."


def run_git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
    return subprocess.run(
        ["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo: Path, name: str, content: str = "x\n") -> None:
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(content)
    run_git(repo, "add", name)
    run_git(repo, "commit", "-q", "-m", f"add {name}")


def hook(mode: str, payload: dict[str, object], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [HOOK_PYTHON, str(HOOK), mode],
        input=json.dumps({"cwd": str(cwd), **payload}),
        capture_output=True,
        text=True,
        check=False,
    )


def gate(repo: Path, command: str) -> subprocess.CompletedProcess[str]:
    return hook(
        "gate",
        {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}},
        repo,
    )


def record_skill(repo: Path, skill: str) -> None:
    result = hook(
        "record",
        {"hook_event_name": "PostToolUse", "tool_name": "Skill", "tool_input": {"skill": skill}},
        repo,
    )
    assert result.returncode == 0, result.stderr


def pr_create(body: str = GOOD_BODY) -> str:
    return f"GH_TOKEN=x gh pr create --title t --body {json.dumps(body)}"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    run_git(tmp_path, "init", "-q", "-b", "main")
    commit(tmp_path, "README.md")
    run_git(tmp_path, "checkout", "-q", "-b", "feature")
    return tmp_path


@pytest.fixture
def code_repo(repo: Path) -> Path:
    commit(repo, "src/app.py", "print('oi')\n")
    return repo


def test_ignores_other_commands(code_repo: Path) -> None:
    assert gate(code_repo, "git status").returncode == 0
    assert gate(code_repo, "gh pr view 1").returncode == 0


@pytest.mark.parametrize(
    "command",
    [
        'echo "use gh pr create depois das revisões"',
        "cat <<'EOF'\nRode `gh pr create` só no fim.\nEOF",
        "grep -rn 'gh pr create' docs/",
    ],
)
def test_ignores_mentions_of_the_command(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 0


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --title t",
        "GH_TOKEN=$(gh auth token --user bot) gh pr create --title t",
        "env GH_TOKEN=x gh pr new --title t",
        "git push -u origin HEAD && gh pr create --title t",
        "/usr/local/bin/gh pr create --title t",
        "bash -c 'gh pr create --title t'",
        "echo ok; $(gh pr create --title t)",
    ],
)
def test_detects_command_forms(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 2


def test_blocks_without_reviews(code_repo: Path) -> None:
    result = gate(code_repo, pr_create())
    assert result.returncode == 2
    assert "/code-review" in result.stderr
    assert "/security-review" in result.stderr


def test_blocks_with_only_code_review_on_code_diff(code_repo: Path) -> None:
    record_skill(code_repo, "code-review")
    result = gate(code_repo, pr_create())
    assert result.returncode == 2
    assert "falta rodar /security-review" in result.stderr


def test_allows_after_both_reviews(code_repo: Path) -> None:
    record_skill(code_repo, "code-review")
    record_skill(code_repo, "plugin:security-review")
    assert gate(code_repo, pr_create()).returncode == 0


def test_new_commit_invalidates_reviews(code_repo: Path) -> None:
    record_skill(code_repo, "code-review")
    record_skill(code_repo, "security-review")
    commit(code_repo, "src/other.py")
    assert gate(code_repo, pr_create()).returncode == 2


def test_blocks_when_body_lacks_summary(code_repo: Path) -> None:
    record_skill(code_repo, "code-review")
    record_skill(code_repo, "security-review")
    result = gate(code_repo, pr_create(body="sem resumo"))
    assert result.returncode == 2
    assert "corpo do PR" in result.stderr


def test_reads_body_file(code_repo: Path) -> None:
    record_skill(code_repo, "code-review")
    record_skill(code_repo, "security-review")
    (code_repo / "body.md").write_text(GOOD_BODY)
    assert gate(code_repo, "gh pr create --title t --body-file body.md").returncode == 0


def test_docs_only_diff_skips_security_review(repo: Path) -> None:
    commit(repo, "docs/guide.md")
    record_skill(repo, "code-review")
    assert gate(repo, pr_create(body="Resumo /code-review: nada.")).returncode == 0


def test_user_typed_slash_command_records(code_repo: Path) -> None:
    for prompt in ("/code-review", "/security-review high"):
        payload: dict[str, object] = {"hook_event_name": "UserPromptSubmit", "prompt": prompt}
        result = hook("record", payload, code_repo)
        assert result.returncode == 0
    assert gate(code_repo, pr_create()).returncode == 0


def test_unrelated_skill_does_not_record(code_repo: Path) -> None:
    record_skill(code_repo, "simplify")
    assert gate(code_repo, pr_create()).returncode == 2


def test_help_is_not_blocked(code_repo: Path) -> None:
    assert gate(code_repo, "gh pr create --help").returncode == 0


@pytest.mark.parametrize(
    "command",
    [
        "{ gh pr create --title t; }",
        "if true; then gh pr create --title t; fi",
        'bash -lc "gh pr create --title t"',
        "gh api repos/o/r/pulls -f head=feature -f base=main",
        "gh api --method POST repos/o/r/pulls --input pr.json",
    ],
)
def test_detects_less_common_forms(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 2


def test_ignores_read_only_api_calls(code_repo: Path) -> None:
    assert gate(code_repo, "gh api repos/o/r/pulls").returncode == 0
    assert gate(code_repo, "gh api repos/o/r/pulls/1/comments -f body=x").returncode == 0


def test_help_inside_body_does_not_bypass(code_repo: Path) -> None:
    result = gate(code_repo, 'gh pr create --title t --body "adiciona a flag --help"')
    assert result.returncode == 2


def test_summary_must_be_in_body_not_title(code_repo: Path) -> None:
    record_skill(code_repo, "code-review")
    record_skill(code_repo, "security-review")
    command = 'gh pr create --title "code-review security-review" --body x'
    assert gate(code_repo, command).returncode == 2


def test_missing_body_file_is_reported(code_repo: Path) -> None:
    record_skill(code_repo, "code-review")
    record_skill(code_repo, "security-review")
    result = gate(code_repo, "gh pr create --title t --body-file nao-existe.md")
    assert result.returncode == 2
    assert "não consegui ler o corpo do PR nao-existe.md" in result.stderr


def test_body_file_expands_variables(code_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    record_skill(code_repo, "code-review")
    record_skill(code_repo, "security-review")
    (code_repo / "body.md").write_text(GOOD_BODY)
    monkeypatch.setenv("PR_DIR", str(code_repo))
    assert gate(code_repo, 'gh pr create --title t -F "$PR_DIR/body.md"').returncode == 0


def test_body_via_stdin_heredoc(code_repo: Path) -> None:
    record_skill(code_repo, "code-review")
    record_skill(code_repo, "security-review")
    command = f"gh pr create --title t --body-file - <<'EOF'\n{GOOD_BODY}\nEOF"
    assert gate(code_repo, command).returncode == 0


def test_head_must_be_the_reviewed_commit(code_repo: Path) -> None:
    run_git(code_repo, "branch", "other", "main")
    record_skill(code_repo, "code-review")
    record_skill(code_repo, "security-review")
    result = gate(code_repo, f"gh pr create --head other --body {json.dumps(GOOD_BODY)}")
    assert result.returncode == 2
    assert "head other" in result.stderr
    assert gate(code_repo, f"gh pr create -H feature -b {json.dumps(GOOD_BODY)}").returncode == 0


def test_pushed_branch_must_match_head(code_repo: Path) -> None:
    record_skill(code_repo, "code-review")
    record_skill(code_repo, "security-review")
    run_git(code_repo, "update-ref", "refs/remotes/origin/feature", "main")
    result = gate(code_repo, pr_create())
    assert result.returncode == 2
    assert "Faça push" in result.stderr


@pytest.mark.parametrize(("args", "recorded"), [("42", False), ("high", True), ("--fix", True)])
def test_review_of_other_target_is_not_recorded(code_repo: Path, args: str, recorded: bool) -> None:
    result = hook(
        "record",
        {
            "hook_event_name": "PostToolUse",
            "tool_name": "Skill",
            "tool_input": {"skill": "code-review", "args": args},
        },
        code_repo,
    )
    assert result.returncode == 0
    status = subprocess.run(
        [HOOK_PYTHON, str(HOOK), "status"],
        cwd=code_repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert ("/code-review: ok" in status) is recorded


def test_slash_command_with_other_target_is_not_recorded(code_repo: Path) -> None:
    prompt = "/code-review 42"
    payload: dict[str, object] = {"hook_event_name": "UserPromptSubmit", "prompt": prompt}
    assert hook("record", payload, code_repo).returncode == 0
    record_skill(code_repo, "security-review")
    assert gate(code_repo, pr_create()).returncode == 2


def reviewed(repo: Path) -> Path:
    record_skill(repo, "code-review")
    record_skill(repo, "security-review")
    return repo


@pytest.mark.parametrize(
    "command",
    [
        "gh pr -R o/r create --title t",
        "gh pr --repo=o/r create --title t",
        "timeout 60 gh pr create --title t",
        "nice -n 5 gh pr create --title t",
        "printf 'x' | xargs -n1 gh pr create --title",
        "gh api graphql -f query='mutation { createPullRequest(input: {}) { clientMutationId } }'",
        "gh pr create --title -h",
    ],
)
def test_detects_second_round_forms(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 2


def test_head_flag_also_checks_pushed_branch(code_repo: Path) -> None:
    reviewed(code_repo)
    run_git(code_repo, "update-ref", "refs/remotes/origin/feature", "main")
    result = gate(code_repo, f"gh pr create --head feature --body {json.dumps(GOOD_BODY)}")
    assert result.returncode == 2
    assert "Faça push" in result.stderr


@pytest.mark.parametrize("path", [".claude/agents/x.md", "CLAUDE.md", "sub/AGENTS.md"])
def test_agent_config_markdown_needs_security_review(repo: Path, path: str) -> None:
    commit(repo, path)
    record_skill(repo, "code-review")
    result = gate(repo, pr_create())
    assert result.returncode == 2
    assert "falta rodar /security-review" in result.stderr


def test_lookalike_slash_command_is_not_recorded(code_repo: Path) -> None:
    payload: dict[str, object] = {"hook_event_name": "UserPromptSubmit", "prompt": "/code-review-x"}
    assert hook("record", payload, code_repo).returncode == 0
    record_skill(code_repo, "security-review")
    assert gate(code_repo, pr_create()).returncode == 2


def test_review_of_range_ending_at_head_is_recorded(code_repo: Path) -> None:
    payload: dict[str, object] = {
        "hook_event_name": "UserPromptSubmit",
        "prompt": "/code-review main...HEAD",
    }
    assert hook("record", payload, code_repo).returncode == 0
    record_skill(code_repo, "security-review")
    assert gate(code_repo, pr_create()).returncode == 0


def test_body_from_cat_substitution(code_repo: Path) -> None:
    reviewed(code_repo)
    (code_repo / "body.md").write_text(GOOD_BODY)
    assert gate(code_repo, 'gh pr create --title t --body "$(cat body.md)"').returncode == 0


def test_api_get_with_fields_is_not_a_create(code_repo: Path) -> None:
    assert gate(code_repo, "gh api repos/o/r/pulls -X GET -f state=open").returncode == 0


def test_api_create_reads_body_and_head_fields(code_repo: Path) -> None:
    reviewed(code_repo)
    run_git(code_repo, "branch", "other", "main")
    base = "gh api -X POST repos/o/r/pulls -f head=feature -f base=main"
    title_only = f"{base} -f title='code-review security-review' -f body=x"
    assert gate(code_repo, title_only).returncode == 2
    other_head = f"gh api repos/o/r/pulls -f head=other -f body={json.dumps(GOOD_BODY)}"
    assert gate(code_repo, other_head).returncode == 2
    assert gate(code_repo, f"{base} -f body={json.dumps(GOOD_BODY)}").returncode == 0


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --title t --body-file - <<'EOF'\nadiciona a flag -h\nEOF",
        "gh pr create --help; gh pr create --title t --body x",
        "gh api repos/o/r/pulls -fhead=feature -fbase=main -ftitle=t",
        "gh api graphql -F query=@m.graphql",
        'gh "pr" create --title t',
        "cd .. && gh pr create --title t --body x",
    ],
)
def test_detects_third_round_forms(code_repo: Path, command: str) -> None:
    (code_repo / "m.graphql").write_text("mutation { createPullRequest(input: {}) { x } }")
    assert gate(code_repo, command).returncode == 2


def test_cd_before_create_is_blocked_even_when_reviewed(code_repo: Path) -> None:
    reviewed(code_repo)
    result = gate(code_repo, f"cd . && gh pr create --body {json.dumps(GOOD_BODY)}")
    assert result.returncode == 2
    assert "cd/pushd" in result.stderr


@pytest.mark.parametrize("args", ["HEAD..HEAD", "HEAD~1..HEAD", "main..feature~1"])
def test_partial_range_review_is_not_recorded(code_repo: Path, args: str) -> None:
    commit(code_repo, "src/more.py")
    for review in ("code-review", "security-review"):
        result = hook(
            "record",
            {
                "hook_event_name": "PostToolUse",
                "tool_name": "Skill",
                "tool_input": {"skill": review, "args": args},
            },
            code_repo,
        )
        assert result.returncode == 0
    assert gate(code_repo, pr_create()).returncode == 2


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create --title t --body x --help=false",
        "sudo -u bot gh pr create --title t",
        "command -p gh pr create --title t",
        "\\gh pr create --title t",
        "! gh pr create --title t",
        "env -C /tmp gh pr create --title t",
    ],
)
def test_detects_fourth_round_forms(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 2


def test_env_chdir_counts_as_directory_change(code_repo: Path) -> None:
    reviewed(code_repo)
    result = gate(code_repo, f"env -C . gh pr create --body {json.dumps(GOOD_BODY)}")
    assert result.returncode == 2
    assert "cd/pushd" in result.stderr


@pytest.mark.parametrize(
    "path", ["claude.md", "plugins/x/skills/y/SKILL.md", "p/.claude-plugin/a.md"]
)
def test_more_agent_config_markdown_needs_security_review(repo: Path, path: str) -> None:
    commit(repo, path)
    record_skill(repo, "code-review")
    assert gate(repo, pr_create()).returncode == 2


def test_pr_number_target_is_never_recorded(code_repo: Path) -> None:
    result = hook(
        "record",
        {
            "hook_event_name": "PostToolUse",
            "tool_name": "Skill",
            "tool_input": {"skill": "code-review", "args": "1234"},
        },
        code_repo,
    )
    assert result.returncode == 0
    record_skill(code_repo, "security-review")
    assert gate(code_repo, pr_create()).returncode == 2


def test_upstream_with_other_name_must_match_head(code_repo: Path) -> None:
    commit(code_repo, "src/more.py")
    reviewed(code_repo)
    run_git(code_repo, "remote", "add", "origin", str(code_repo))
    run_git(code_repo, "update-ref", "refs/remotes/origin/bme", "HEAD~1")  # commit não revisado
    run_git(code_repo, "config", "branch.feature.remote", "origin")
    run_git(code_repo, "config", "branch.feature.merge", "refs/heads/bme")
    result = gate(code_repo, pr_create())
    assert result.returncode == 2
    assert "@{upstream}" in result.stderr


def test_other_body_forms_are_read(code_repo: Path) -> None:
    reviewed(code_repo)
    (code_repo / "b.md").write_text(GOOD_BODY)
    heredoc = f"gh pr create --title t --body-file - <<'PR-BODY'\n{GOOD_BODY}\nPR-BODY"
    assert gate(code_repo, heredoc).returncode == 0
    assert gate(code_repo, 'gh pr create --title t -b "$(< b.md)"').returncode == 0


@pytest.mark.parametrize(
    "command",
    [
        "if gh pr create --title t --body x; then echo ok; fi",
        "while ! gh pr create --title t; do sleep 1; done",
        "until gh pr create --title t; do sleep 1; done",
        "printf 'x' | xargs -I {} gh pr create --title {}",
    ],
)
def test_detects_fifth_round_forms(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 2


@pytest.mark.parametrize(
    "prefix", ["bash -c 'cd ../x && ", "if cd ../x; then ", "builtin cd ../x; ", "command cd x; "]
)
def test_any_cd_before_create_is_blocked(code_repo: Path, prefix: str) -> None:
    reviewed(code_repo)
    result = gate(code_repo, f"{prefix}gh pr create --body {json.dumps(GOOD_BODY)}")
    assert result.returncode == 2
    assert "cd/pushd" in result.stderr


def test_heredoc_lines_are_text_not_commands(code_repo: Path) -> None:
    command = "python3 - <<'PY'\nexemplos = [\ngh pr create -t t -b x\n]\nPY"
    assert gate(code_repo, command).returncode == 0


def test_mixed_case_claude_dir_needs_security_review(repo: Path) -> None:
    commit(repo, ".Claude/agents/x.md")
    record_skill(repo, "code-review")
    assert gate(repo, pr_create()).returncode == 2


def test_upstream_inherited_from_base_does_not_block(code_repo: Path) -> None:
    reviewed(code_repo)
    run_git(code_repo, "remote", "add", "origin", str(code_repo))
    run_git(code_repo, "update-ref", "refs/remotes/origin/main", "main")
    run_git(code_repo, "update-ref", "refs/remotes/origin/feature", "HEAD")
    run_git(code_repo, "config", "branch.feature.remote", "origin")
    run_git(code_repo, "config", "branch.feature.merge", "refs/heads/main")
    assert gate(code_repo, pr_create()).returncode == 0


def test_root_repo_flag_before_pr_is_detected(code_repo: Path) -> None:
    assert gate(code_repo, "gh -R o/r pr create --title t").returncode == 2
    assert gate(code_repo, "gh --repo=o/r pr create --title t").returncode == 2


def test_hash_inside_word_is_not_a_comment(code_repo: Path) -> None:
    reviewed(code_repo)
    run_git(code_repo, "branch", "other", "main")
    command = f"gh pr create --body {json.dumps(GOOD_BODY)} --title Fix#1 --head other"
    assert gate(code_repo, command).returncode == 2


def test_api_title_file_does_not_count_as_body(code_repo: Path) -> None:
    reviewed(code_repo)
    (code_repo / "t.txt").write_text("code-review security-review")
    command = "gh api -X POST repos/o/r/pulls -f head=feature -F title=@t.txt -f body=x"
    assert gate(code_repo, command).returncode == 2


@pytest.mark.parametrize(
    "command",
    [
        'git commit -m "Ajusta texto do gh pr create"',
        'echo "passo final; gh pr create"',
        "git log --grep 'then gh pr new'",
    ],
)
def test_quoted_text_is_not_a_command(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 0


@pytest.mark.parametrize(
    "command",
    [
        "eval 'gh pr create --title t'",
        'x="$(gh pr create --title t)"',
        'bash -c "echo oi; gh pr create --title t"',
    ],
)
def test_commands_inside_shell_strings_are_detected(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 2


def test_stdin_body_from_another_command_does_not_count(code_repo: Path) -> None:
    reviewed(code_repo)
    (code_repo / "b.md").write_text("x")
    command = f"cat b.md | gh pr create --title t -F - ; cat <<EOF\n{GOOD_BODY}\nEOF"
    assert gate(code_repo, command).returncode == 2


def test_only_last_body_counts(code_repo: Path) -> None:
    reviewed(code_repo)
    command = f"gh pr create --title t --body {json.dumps(GOOD_BODY)} --body real"
    assert gate(code_repo, command).returncode == 2


def test_single_quoted_substitution_is_literal(code_repo: Path) -> None:
    reviewed(code_repo)
    (code_repo / "good.md").write_text(GOOD_BODY)
    assert gate(code_repo, "gh pr create --title t --body '$(cat good.md)'").returncode == 2


def test_git_before_create_in_same_command_is_blocked(code_repo: Path) -> None:
    reviewed(code_repo)
    result = gate(code_repo, f"git commit -qam x && gh pr create --body {json.dumps(GOOD_BODY)}")
    assert result.returncode == 2
    assert "Rode o git num comando separado" in result.stderr


def test_unparseable_command_is_blocked_even_with_names_in_title(code_repo: Path) -> None:
    reviewed(code_repo)
    command = "bash -c 'gh pr create --body x --title \"code-review security-review\"'"
    assert gate(code_repo, command).returncode == 2


@pytest.mark.parametrize(
    "command",
    [
        "# don't forget the title\ngh pr create --title x --body y",
        '"gh" pr create --title x --body y',
        "'gh' pr create --title x --body y",
        "/usr/bin/env gh pr create --title x --body y",
    ],
)
def test_detects_seventh_round_forms(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 2


def test_command_in_comment_is_ignored(code_repo: Path) -> None:
    assert gate(code_repo, "ls  # depois: gh pr create").returncode == 0


def test_trailing_comment_with_apostrophe_is_fine(code_repo: Path) -> None:
    reviewed(code_repo)
    assert gate(code_repo, f"{pr_create()} # it's fine").returncode == 0


def test_line_continuation_keeps_stdin_body(code_repo: Path) -> None:
    reviewed(code_repo)
    command = f"gh pr create \\\n  --title x \\\n  --body-file - <<'EOF'\n{GOOD_BODY}\nEOF"
    assert gate(code_repo, command).returncode == 0


def test_redirect_char_inside_quotes_is_text(code_repo: Path) -> None:
    reviewed(code_repo)
    (code_repo / "b.md").write_text(GOOD_BODY)
    assert gate(code_repo, 'gh pr create --title "a<b" --body-file - < b.md').returncode == 0


@pytest.mark.parametrize(
    "command",
    [
        "gh api /graphql -f query='mutation { createPullRequest(input: {}) { x } }'",
        "gh api https://api.github.com/graphql -f query='mutation { createPullRequest { x } }'",
        'gh api graphql -f query="$(cat m.graphql)"',
        "watch -n 5 gh pr create -t x",
    ],
)
def test_detects_eighth_round_forms(code_repo: Path, command: str) -> None:
    (code_repo / "m.graphql").write_text("mutation { createPullRequest(input: {}) { x } }")
    assert gate(code_repo, command).returncode == 2


@pytest.mark.parametrize("wrapper", ["sudo -u ", "xargs -a ", "watch -n "])
def test_long_wrapper_chains_do_not_hang(code_repo: Path, wrapper: str) -> None:
    started = time.monotonic()
    assert gate(code_repo, wrapper * 40 + "echo").returncode == 0
    assert time.monotonic() - started < 5


def test_stderr_redirect_keeps_stdin_body(code_repo: Path) -> None:
    reviewed(code_repo)
    (code_repo / "body.md").write_text(GOOD_BODY)
    assert gate(code_repo, "gh pr create -t x -F - 2>&1 < body.md").returncode == 0


def test_upstream_on_other_remote_base_does_not_block(code_repo: Path) -> None:
    reviewed(code_repo)
    run_git(code_repo, "remote", "add", "upstream", str(code_repo))
    run_git(code_repo, "update-ref", "refs/remotes/upstream/main", "main")
    run_git(code_repo, "config", "branch.feature.remote", "upstream")
    run_git(code_repo, "config", "branch.feature.merge", "refs/heads/main")
    assert gate(code_repo, pr_create()).returncode == 0


@pytest.mark.parametrize("extra", ['Use `--body "$(cat x)"`.', 'Tela de 5" no exemplo.'])
def test_heredoc_inside_body_substitution_is_read(code_repo: Path, extra: str) -> None:
    reviewed(code_repo)
    body = f"{extra}\n## Revisões\n- /code-review: ok\n- /security-review: ok"
    command = f"GH_TOKEN=x gh pr create --title t --body \"$(cat <<'EOF'\n{body}\nEOF\n)\""
    assert gate(code_repo, command).returncode == 0


def test_heredoc_body_substitution_without_summary_is_blocked(code_repo: Path) -> None:
    reviewed(code_repo)
    command = "gh pr create --title t --body \"$(cat <<'EOF'\nsem resumo\nEOF\n)\""
    assert gate(code_repo, command).returncode == 2


def test_many_quoted_assignments_do_not_hang(code_repo: Path) -> None:
    started = time.monotonic()
    assert gate(code_repo, 'X="v" ' * 40 + "make").returncode == 0
    assert time.monotonic() - started < 5


def test_accented_doc_names_count_as_docs(repo: Path) -> None:
    commit(repo, "docs/retros/sessão.md")
    record_skill(repo, "code-review")
    assert gate(repo, pr_create(body="Resumo /code-review: nada.")).returncode == 0


def test_quoted_full_path_is_detected(code_repo: Path) -> None:
    assert gate(code_repo, '"/usr/local/bin/gh" pr create -t t').returncode == 2


@pytest.mark.parametrize("prefix", ['git log -1 --format="%cd %s"; ', "# rode cd depois\n"])
def test_cd_in_format_or_comment_is_not_a_directory_change(code_repo: Path, prefix: str) -> None:
    reviewed(code_repo)
    assert gate(code_repo, prefix + pr_create()).returncode == 0


def test_read_only_graphql_followed_by_other_command(code_repo: Path) -> None:
    command = "gh api graphql -f query='{viewer{login}}' && echo createPullRequest"
    assert gate(code_repo, command).returncode == 0


def test_git_fetch_before_create_is_blocked(code_repo: Path) -> None:
    reviewed(code_repo)
    assert gate(code_repo, f"git fetch origin && {pr_create()}").returncode == 2


def test_body_heredoc_is_not_taken_from_title(code_repo: Path) -> None:
    reviewed(code_repo)
    title = "--title \"$(cat <<'T'\ncode-review security-review\nT\n)\""
    command = f"gh pr create {title} --body \"$(cat <<'EOF'\nnada\nEOF\n)\""
    result = gate(code_repo, command)
    assert result.returncode == 2
    assert "mais de um heredoc" in result.stderr


@pytest.mark.parametrize(
    "command",
    [
        "GH_TOKEN=`gh auth token` gh pr create -t x",
        "GH_TOKEN=$(gh auth token --user $(git config user.name)) gh pr create -t x",
        "timeout -s KILL 60 gh pr create --title t --body x",
        "doas gh pr create -t x",
        "gh -R o/r pr create -t $'it\\'s' -b x",
        "gh api \\\n repos/o/r/pulls -f title=$'it\\'s'",
    ],
)
def test_detects_tenth_round_forms(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 2


@pytest.mark.parametrize("wrapper", ["env -u ", "nice -n ", "timeout -s "])
def test_env_and_nice_chains_do_not_hang(code_repo: Path, wrapper: str) -> None:
    started = time.monotonic()
    assert gate(code_repo, "env " + "-u " * 60 + "x echo").returncode == 0
    assert gate(code_repo, wrapper * 60 + "echo").returncode == 0
    assert time.monotonic() - started < 5


def test_reviewed_pr_through_sh_c_is_allowed(code_repo: Path) -> None:
    reviewed(code_repo)
    command = "bash -c \"gh pr create --title t --body 'code-review security-review'\""
    assert gate(code_repo, command).returncode == 0


def test_gh_pr_checkout_before_create_is_blocked(code_repo: Path) -> None:
    reviewed(code_repo)
    assert gate(code_repo, f"gh pr checkout 7 && {pr_create()}").returncode == 2


@pytest.mark.parametrize(
    "command",
    [
        "gh pr create -t T -b x\nls --help",
        "gh pr create -t T -b x\ngh pr view -h",
        "echo $'it\\'s'; gh pr create -t T -b x",
        "cat > b.md <<\\EOF\nit's ok\nEOF\ngh pr create -t T -F b.md",
        "gh api https://ghe.example/api/graphql -f query='mutation { createPullRequest { x } }'",
        "gh pr \\\n  create -t x",
    ],
)
def test_detects_eleventh_round_forms(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 2


def test_next_line_flags_do_not_override_body_or_head(code_repo: Path) -> None:
    reviewed(code_repo)
    run_git(code_repo, "branch", "other", "main")
    command = (
        "gh pr create -H other -b 'sem resumo'\necho -b 'code-review security-review' -H feature"
    )
    assert gate(code_repo, command).returncode == 2


@pytest.mark.parametrize(
    "command",
    [
        'echo "$(gh pr create -F b.md -t "T" -H other)"',
        "gh pr create -F b.md 2>/dev/null -H other",
    ],
)
def test_head_after_quotes_or_redirect_is_still_checked(code_repo: Path, command: str) -> None:
    reviewed(code_repo)
    run_git(code_repo, "branch", "other", "main")
    (code_repo / "b.md").write_text(GOOD_BODY)
    assert gate(code_repo, command).returncode == 2


def test_head_with_substitution_is_explained(code_repo: Path) -> None:
    reviewed(code_repo)
    (code_repo / "b.md").write_text(GOOD_BODY)
    command = 'gh pr create -t T --body-file b.md --head "$(git branch --show-current)"'
    result = gate(code_repo, command)
    assert result.returncode == 2
    assert "Omita o --head" in result.stderr


@pytest.mark.parametrize(
    "command",
    [
        'N="$(gh api repos/o/r/pulls --jq length)"; echo $N',
        "echo \"$(gh api graphql -f query='{viewer{login}}')\"",
        'X="$(gh pr view 1 --json url)"; echo new',
        "git commit -m 'docs: troque $(gh pr create) por --body-file'",
    ],
)
def test_read_only_or_literal_gh_is_not_blocked(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 0


def test_graphql_query_in_variable_fails_closed(code_repo: Path) -> None:
    command = 'Q=$(cat mutation.graphql); gh api graphql -f query="$Q" -f head=x'
    assert gate(code_repo, command).returncode == 2


@pytest.mark.parametrize(
    "command",
    [
        "bash -c 'gh pr create --body-file - < body.md'",
        'bash -c "gh pr create -b \\"/code-review /security-review\\""',
    ],
)
def test_reviewed_pr_inside_sh_c_reads_body(code_repo: Path, command: str) -> None:
    reviewed(code_repo)
    (code_repo / "body.md").write_text(GOOD_BODY)
    assert gate(code_repo, command).returncode == 0


@pytest.mark.parametrize("prefix", ["git branch --show-current && ", "git log --grep fetch; "])
def test_read_only_git_before_create_is_fine(code_repo: Path, prefix: str) -> None:
    reviewed(code_repo)
    (code_repo / "body.md").write_text(GOOD_BODY)
    assert gate(code_repo, prefix + "gh pr create -F body.md").returncode == 0


@pytest.mark.parametrize(
    "command",
    [
        "echo x\\ #y; gh pr create --fill",
        "echo $(date)#x; gh pr create --fill",
        'echo "<<EOF"\ngh pr create --fill\nEOF',
        "# nota <<EOF\ngh pr create --fill\nEOF",
        "2>/dev/null gh pr create --fill",
        ">out.log gh pr create --fill",
        "X=1 2>&1 gh pr create --fill",
        "case x in x) gh pr create --fill;; esac",
        "coproc gh pr create --fill",
        "exec -a x gh pr create --fill",
        "arch -arm64 gh pr create --fill",
        "caffeinate -i gh pr create --fill",
    ],
)
def test_detects_thirteenth_round_forms(code_repo: Path, command: str) -> None:
    assert gate(code_repo, command).returncode == 2


def test_fifo_body_file_fails_closed_without_hanging(code_repo: Path) -> None:
    reviewed(code_repo)
    os.mkfifo(code_repo / "b")
    started = time.monotonic()
    assert gate(code_repo, "gh pr create -t t -F b").returncode == 2
    assert gate(code_repo, "gh pr create -t t -F /dev/zero").returncode == 2
    assert time.monotonic() - started < 5


def test_agent_name_is_not_a_review_summary(code_repo: Path) -> None:
    reviewed(code_repo)
    body = "Segunda leitura pelo agente code-reviewer; /security-review: nada."
    assert gate(code_repo, pr_create(body=body)).returncode == 2


FUZZ_UNITS = [
    'X="v"', "X=1", "X=$(a)", "X=`a`", "2>&1", ">o", "> o", "<i", "!", "sudo -u x", "sudo -u",
    "doas -u x", "xargs -a x", "xargs -I {}", "watch -n 5", "arch -arm64", "caffeinate -i",
    "env -u y", "env -u", "env -i", "env", "command -p", "exec -a n", "exec", "time", "nohup",
    "timeout 5", "timeout -s KILL 5", "nice -n 5", "nice", ")", "-u", "-x", "x", "5",
]  # fmt: skip


def test_prefix_regex_has_no_exponential_backtracking() -> None:
    """O regex roda em todo comando Bash: nenhuma combinação de prefixos pode travar."""
    spec = importlib.util.spec_from_file_location("review_gate", HOOK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    started = time.monotonic()
    for a, b in itertools.product(FUZZ_UNITS, repeat=2):
        list(module.GH_RE.finditer(f"{a} {b} " * 20 + "echo"))
    assert time.monotonic() - started < 10


def test_stdin_body_must_hold_the_summary(code_repo: Path) -> None:
    reviewed(code_repo)
    (code_repo / "empty.md").write_text("")
    (code_repo / "body.md").write_text(GOOD_BODY)
    title = '--title "code-review security-review"'
    assert gate(code_repo, f"gh pr create {title} --body-file - < empty.md").returncode == 2
    assert gate(code_repo, "gh pr create --title t --body-file - < body.md").returncode == 0


def test_nested_claude_dir_markdown_needs_security_review(repo: Path) -> None:
    commit(repo, "tools/.claude/agents/x.md")
    record_skill(repo, "code-review")
    assert gate(repo, pr_create()).returncode == 2


def test_unexpected_error_fails_closed(tmp_path: Path) -> None:
    result = gate(tmp_path / "nao-existe", "gh pr create --title t")
    assert result.returncode == 2
    assert "erro inesperado" in result.stderr
