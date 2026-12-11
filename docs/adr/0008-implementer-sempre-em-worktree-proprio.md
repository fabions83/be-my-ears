# ADR-0008: `implementer` sempre num worktree próprio (`isolation: "worktree"`)

- **Status:** substituída pela ADR-0014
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
Isso vale também quando ela roda num worktree aberto só para a conversa sobre a issue: a
conversa acontece nele, e o código, no worktree do `implementer`. Substitui a exceção do
"worktree dedicado à issue" da ADR-0006 (decisão 1); o resto daquela decisão continua.

## Alternativas consideradas

- **Opção B: checagem própria para o worktree dedicado** (ex.: `git merge-base --is-ancestor
  origin/main HEAD`, ou comparar só `CLAUDE.md` e `.claude/`) — mais regras e mais casos para
  um ganho pequeno: o worktree de `isolation` já dá ao agente uma pasta só dele.

## Consequências

- A retomada tem um caso só: o `implementer` sempre tem um worktree em `.claude/worktrees/`,
  e o worktree da sessão principal nunca é o que se pede para liberar.
- A checagem do checkout em dia (ADR-0006) vale para o worktree da sessão como para qualquer
  checkout: com o `HEAD` igual a `origin/main` (numa branch ou destacado), segue. Como o git
  não deixa a `main` aberta em dois worktrees, um worktree da sessão atrás de `origin/main`
  cai em "outro caso" e gera aviso ao humano; isso é esperado, e a BME-17 segue com essa
  pendência.
- Mesmo numa sessão aberta para a issue, o `implementer` trabalha em `.claude/worktrees/`, e
  não na pasta da conversa.
- Voltar a permitir o `implementer` sem `isolation` pede uma ADR nova.
