# ADR-0008: `implementer` sempre num worktree próprio (`isolation: "worktree"`)

- **Status:** aceita
- **Data:** 2026-12-08
- **Issue:** BME-17 (decisão do humano, opção A), aplicada na BME-18

## Contexto

A ADR-0006 (decisão 1) manda a sessão principal chamar o `implementer` com
`isolation: "worktree"`, salvo quando ela mesma já está num worktree dedicado à issue: aí ela
podia chamá-lo sem `isolation`, e ele trabalhava nessa pasta. As revisões da BME-13 e da
BME-15 acharam dois problemas nessa exceção:

- a checagem do checkout em dia cai sempre em "outra branch → avisa o humano", antes de toda
  delegação e retomada;
- a retomada por um `implementer` novo manda chamá-lo sempre com `isolation`, o que leva a um
  pedido para liberar o worktree da própria sessão principal.

A BME-17 pôs duas opções para o humano: (A) tirar a exceção e exigir sempre `isolation`; (B)
definir uma checagem própria para esse caso. O humano escolheu a opção A.

## Decisão

A sessão principal chama o `implementer` **sempre** com `isolation: "worktree"`, sem exceção.
Isso vale também quando ela roda num worktree aberto só para a issue (ex.: um worktree do
Orca): esse worktree fica na `main`, e a conversa acontece nele. Substitui a exceção do
"worktree dedicado à issue" da ADR-0006 (decisão 1); o resto daquela decisão continua.

## Alternativas consideradas

- **Opção B: checagem própria para o worktree dedicado** (ex.: `git merge-base --is-ancestor
  origin/main HEAD`, ou comparar só `CLAUDE.md` e `.claude/`) — mais regras e mais casos para
  um ganho pequeno: o worktree de `isolation` já dá ao agente uma pasta só dele.

## Consequências

- A checagem do checkout em dia e a retomada têm um caso só, o da ADR-0006.
- Mesmo numa sessão aberta para a issue, o `implementer` trabalha em `.claude/worktrees/`, e
  não na pasta da conversa.
- Voltar a permitir o `implementer` sem `isolation` pede uma ADR nova.
