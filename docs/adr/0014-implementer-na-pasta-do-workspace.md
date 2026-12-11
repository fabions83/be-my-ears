# ADR-0014: `implementer` na pasta do workspace do Orca, sem `isolation`

- **Status:** aceita
- **Data:** 2026-12-10
- **Issue:** BME-29

## Contexto

Desde a ADR-0008, o `implementer` sempre trabalha num worktree isolado, em
`.claude/worktrees/` (`isolation: "worktree"`). O painel de git do Orca só mostra a pasta
aberta no workspace, e por isso o humano não vê na IDE as mudanças do agente. O isolamento
também trouxe regras só para ele: liberar o worktree antigo na retomada (`git worktree
remove` e as "três condições" da ADR-0006) e a checagem do checkout que avisa sempre que a
sessão não está na `main`.

No início do projeto (BME-5, BME-7), cada issue rodava num workspace do Orca, e o trabalho
acontecia na pasta desse workspace. O humano decidiu voltar a esse funcionamento, com o
mínimo de regras novas.

## Decisão

1. **Workspace por issue.** Cada issue roda num workspace do Orca aberto para ela. A sessão
   que delega roda nesse workspace e chama o `implementer` **sem** `isolation`; ele trabalha
   na pasta da sessão. O paralelismo vem de abrir mais de um workspace. O checkout principal,
   na `main`, fica só para conversa e planejamento: na `main` ou com `HEAD` destacado, a
   sessão não delega e pede ao humano que abra um workspace, e o `implementer` para e
   pergunta.
2. **Instruções em dia.** As definições dos agentes, o `CLAUDE.md` e os hooks são lidos da
   pasta do workspace. Antes de delegar, a sessão roda `git fetch origin` e
   `git merge-base --is-ancestor origin/main HEAD`. Saída 0, segue; outra, avisa o humano e
   não mexe no workspace. Se a atualização mudar `CLAUDE.md` ou `.claude/`, a sessão avisa
   que pode precisar ser reiniciada; se mudar os docs do fluxo, lê de novo. A checagem não
   vale na retomada: atualizar a branch de um agente parado mudaria o `HEAD` dos dados de
   retomada. Substitui a decisão 4 da ADR-0006 e o ponteiro para "Checkout em dia" da
   ADR-0007.
3. **Branch.** O `implementer` usa a branch do workspace, sem criar outra. Nem o hook
   `review_gate.py` nem o PR exigem o prefixo `agent/`: o hook só confere que há uma branch
   (não `HEAD` destacado) e que a versão publicada está no commit revisado. O
   `code-reviewer` acha o `BME-n` também em `bme-<n>-...`.
4. **Retomada.** Continuando com `SendMessage` ou chamando um `implementer` novo com os dados
   de retomada, o agente trabalha na mesma pasta, a do workspace. Saem as regras de liberar o
   worktree antigo (`git worktree remove`, as "três condições") e a pasta dos dados de
   retomada. Substitui a decisão 1 da ADR-0006 e, na decisão 2, a parte sobre liberar
   worktree; o pedido de chamar um subagente no lugar do `implementer` continua. Na ADR-0003,
   saem a pasta dos dados de retomada e o "mesmo worktree".

Substitui a ADR-0008. A decisão 3 da ADR-0006 (trabalho próprio diante de mudança
desconhecida) continua.

## Hook `review_gate.py`

Não precisa mudar. O `record`, o `gate` e o `stop` usam o `cwd` do evento e guardam o
estado em `<git-common-dir>/be-my-ears/`, por SHA (revisões) e por `agent_id` e SHA
(paradas). Com o agente na pasta da sessão, o `cwd` de todos os eventos é a mesma pasta, e o
`HEAD` que o hook lê é o do agente. Dois workspaces do mesmo repositório dividem o
`git-common-dir`, mas não se misturam: o estado é separado por commit e por agente. O hook é
carregado de `$CLAUDE_PROJECT_DIR`, a pasta do workspace, o que a decisão 2 mantém em dia.

## Alternativas consideradas

- **Manter o `isolation` e abrir no Orca a pasta do agente** — exige que o humano ache e abra
  uma pasta nova a cada issue e a cada retomada, e mantém as regras de liberar worktree.
- **Sempre criar `agent/bme-<n>-<slug>`** — trocaria a branch do workspace, e o Orca deixaria
  de mostrar a branch que abriu. Nada exige o prefixo.
- **Checar o checkout comparando o `HEAD` com `origin/main`** (regra da ADR-0006) — num
  workspace, o `HEAD` quase nunca é igual a `origin/main` depois do primeiro commit, e a
  checagem avisaria sempre.

## Consequências

- As mudanças do agente aparecem no painel de git do workspace, e o PR abre sem pedido para
  liberar pasta.
- A sessão e o agente dividem a pasta: o humano não deve editar arquivos no workspace
  enquanto o agente trabalha. Mudança que o agente não reconhece continua sendo "pare e
  pergunte".
- Os itens 2, 3, 4, 9 e 10 da BME-17 e o item 1 da BME-22 (worktree e retomada) deixam de
  valer ou são resolvidos aqui.
- Voltar ao worktree isolado pede uma ADR nova.
