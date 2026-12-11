# ADR-0007: `CLAUDE.md` enxuto, com as regras do fluxo lidas sob demanda

- **Status:** aceita (decisão 3 completada, `AGENT_PATHS` explicado e duas regras de volta
  ao `CLAUDE.md` pela ADR-0010; "Checkout em dia" virou "Instruções em dia", e o `isolation`
  saiu, pela ADR-0014)
- **Data:** 2026-12-08
- **Issue:** BME-18

## Contexto

O `CLAUDE.md` chegou a 181 linhas com a BME-13 e a BME-15. Toda sessão e todo subagente o
carregam inteiro, inclusive o `code-reviewer` e o `eval-runner`, que quase não usam o fluxo de
agentes. A maior parte do texto era o passo a passo da issue até o PR (cerca de 90 linhas) e os
avisos no Slack (cerca de 40), que interessam a um agente de cada vez e só em certos momentos.

## Decisão

1. O `CLAUDE.md` fica com o que todos precisam: o que é o projeto, o que ler antes de mudar
   algo, comandos, convenções, segurança e privacidade, e a lista dos agentes. Do fluxo, ficam
   poucas linhas com ponteiros que dizem **quando** ler cada arquivo.
2. As regras do fluxo vão para arquivos lidos sob demanda:
   - `.claude/agents/implementer.md`: o passo a passo da issue até o PR (branch, commits,
     revisões, limite de rodadas, PR), lido por quem implementa.
   - `docs/fluxo-agentes.md`: o que a sessão principal faz ao delegar e retomar (checkout em
     dia, `isolation`, dados de retomada, `SendMessage`, liberar worktree), lido antes de
     delegar e antes de retomar. (Desde a ADR-0014: "Instruções em dia" no lugar do checkout
     em dia, chamada sem `isolation` e nada de liberar worktree.)
   - `docs/avisos-slack.md`: as regras de aviso comuns a todos os agentes (canal, heredoc com
     `'EOF'`, segredo no Keychain, conector só para leitura), lido antes de avisar ou de ler
     uma resposta. Os momentos de aviso de cada agente ficam na definição dele.
3. O conteúdo das regras não muda com a mudança de lugar, salvo as decisões das ADR-0008 e
   ADR-0009, tomadas no mesmo PR, e (acrescentado pela ADR-0010) três regras pequenas,
   descritas nas Consequências: a sessão principal relê os docs do fluxo depois de um
   fast-forward que os muda; as definições dos agentes, o `CLAUDE.md` e os hooks são lidos do
   checkout dela; e o `code-reviewer` lê `docs/avisos-slack.md` na versão de `origin/main`.
   (Desde a ADR-0014, a ADR-0008 foi substituída, e esse checkout é a pasta do workspace do
   Orca, na branch da issue.)

## Alternativas consideradas

- **Manter tudo no `CLAUDE.md`** — cada subagente paga o custo de contexto de regras que não
  usa, e o arquivo cresce a cada pendência do fluxo.
- **Mover tudo para as definições dos agentes** — a sessão principal não é um agente com
  definição própria; as regras dela precisam de um arquivo que ela leia.
- **Usar `@` imports no `CLAUDE.md`** — o arquivo importado é carregado sempre, junto com o
  `CLAUDE.md`, e não reduz o contexto.

## Consequências

- Subagentes como o `code-reviewer` e o `eval-runner` carregam um `CLAUDE.md` de umas 60
  linhas.
- Risco: uma instrução lida sob demanda pode não ser lida. O hook `review_gate.py` continua
  barrando PR sem as revisões, e os ponteiros dizem quando ler. Vale conferir numa issue real
  se o `implementer` e a sessão principal leem os arquivos nos momentos certos.
- Como esses docs são lidos do checkout da sessão principal, um fast-forward que os muda pede
  que ela os leia de novo antes de seguir (`docs/fluxo-agentes.md`, "Checkout em dia").
- `docs/fluxo-agentes.md` e `docs/avisos-slack.md` configuram agentes: o hook
  `review_gate.py` não os trata como "só documentação", e mudá-los pede `/security-review`,
  como mudar o `CLAUDE.md`. O hook os reconhece pelo caminho exato (`AGENT_PATHS`): um doc
  novo do fluxo entra nessa lista e no teste do hook (ADR-0010).
- O `code-reviewer` lê `docs/avisos-slack.md` na versão de `origin/main`, como já faz com o
  script de aviso, para que a branch em revisão não mude as regras dele.
- O `code-reviewer` passa a conferir também `docs/fluxo-agentes.md`, `docs/avisos-slack.md` e
  as definições dos agentes.
- Mudar onde ficam as regras do fluxo pede uma ADR nova.
