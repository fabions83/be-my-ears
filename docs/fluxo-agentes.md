# Fluxo de agentes: o que a sessão principal faz

A sessão principal é a que conversa com o humano. Leia este arquivo **antes de delegar uma
issue ao `implementer` e antes de retomar um agente**. O passo a passo da issue até o PR é do
`implementer` e está em `.claude/agents/implementer.md`; os avisos no Slack, em
`docs/avisos-slack.md`. Decisões: ADR-0003, ADR-0005, ADR-0006, ADR-0007, ADR-0008 e
ADR-0011.

## Delegar

1. Toda tarefa nasce de uma issue no Linear (time BME). Pediram para implementar uma? A sessão
   principal **delega ao agente `implementer`** e não implementa ela mesma: repassa a
   referência da issue e as restrições que o humano deu, sem plano próprio. No fim, relata ao
   humano o link do PR e o resumo das revisões.
2. Antes de delegar, confira o checkout (veja "Checkout em dia", abaixo).
3. Chame o `implementer` **sempre** com `isolation: "worktree"`, para ele trabalhar num
   worktree próprio (em `.claude/worktrees/`), nunca no checkout da sessão principal. Isso
   vale também quando a sessão principal roda num worktree aberto só para a conversa sobre a
   issue: a conversa acontece nele, e o código, no worktree do `implementer` (ADR-0008). A
   checagem de "Checkout em dia" vale para esse worktree como para qualquer checkout.

O `implementer` trabalha de ponta a ponta sem consultar o humano a cada passo e fala com ele
só pelo `#bme-agentes`. Se precisar de uma resposta, avisa no Slack e encerra devolvendo a
pergunta com os **dados de retomada**: a branch, a pasta do worktree, o SHA do último commit
dele, a rodada de revisão em que parou e quais dos avisos "peguei" e "plano" já enviou no
Slack (para um `implementer` novo não repetir nem perder esses avisos).
Commits até esse SHA contam como conhecidos.

## Checkout em dia

As definições dos agentes (`.claude/agents/`), o `CLAUDE.md` e os hooks são lidos do checkout
da sessão principal, não de `origin/main`. Antes de delegar uma issue, e antes de retomar um
agente depois de um merge, a sessão principal roda `git fetch origin` e compara o `HEAD` com
`origin/main`:

- Igual: segue sem aviso, em qualquer branch ou com `HEAD` destacado (ex.: um worktree
  aberto em `origin/main`).
- Na `main`, atrás e sem mudanças locais (`git status --porcelain` vazio): faz o fast-forward
  (`git merge --ff-only origin/main`) e segue.
- Qualquer outro caso (outra branch, mudanças locais, commits na `main` que não estão em
  `origin/main`): não mexe no checkout e avisa o humano antes de delegar. Avançar outra
  branch mudaria o `HEAD` que um agente espera encontrar.

Se o fast-forward mudou `CLAUDE.md` ou `.claude/`, avise também: a sessão já carregou a versão
antiga e pode precisar ser reiniciada (ADR-0006). Se mudou `docs/fluxo-agentes.md` ou
`docs/avisos-slack.md`, leia-os de novo antes de seguir.

## Retomar

A sessão principal repassa a pergunta ao humano e, com a resposta, retoma o `implementer`:

- De preferência, continua o mesmo agente com `SendMessage`: ele segue no mesmo worktree e
  com o mesmo contexto.
- Se não der, chama o `implementer` de novo, com `isolation: "worktree"`, a resposta e os
  dados de retomada. O agente novo nasce em outra pasta, e a branch não pode estar em dois
  worktrees. Quando ele pedir, a sessão principal libera o worktree antigo com
  `git worktree remove <pasta>` (a branch e os commits ficam) e retoma esse mesmo agente novo
  com `SendMessage`, sem criar um terceiro worktree.
- Só remove sem perguntar se as **três condições** valem: a pasta é a que o `implementer`
  informou nos dados de retomada; fica em `.claude/worktrees/` (criada por `isolation`); e
  está limpa (`git -C <pasta> status --porcelain` vazio) e sem trava (sem `locked` em
  `git worktree list --porcelain`). Qualquer outro caso é pergunta para o humano: a pasta pode
  ser dele ou estar em uso por outra sessão.

## Parada sem PR nem pergunta

O `implementer` costumava encerrar logo depois de uma revisão (em geral o `/security-review`),
devolvendo só o relatório dela, sem PR e sem pergunta. O hook `SubagentStop` do
`review_gate.py` pede que ele continue (até três vezes por commit) quando a mensagem final
não tem uma linha começando com `PR: <link>` ou `Dados de retomada:` (ADR-0011). Se ainda
assim ele encerrar desse jeito, a sessão principal o retoma com `SendMessage`, **sem
perguntar ao humano**: diz que siga do passo em que estava, até o PR aberto, e informa a
branch e o SHA que ele deixou. Não é parada com pergunta: nada vai para o humano.

## Pedidos que não exigem decisão do humano

A sessão principal atende sozinha, e depois retoma o agente:

- **Chamar um subagente no lugar do `implementer`.** O `implementer` chama o `code-reviewer`
  e o `eval-runner` com a ferramenta `Agent`. Se ela faltar ou a chamada falhar, ele pede à
  sessão principal: chame o subagente com a mesma base e branch, pelo nome (ex.:
  "revise origin/main...agent/bme-7-eval-sintetico"), sem o raciocínio de quem implementou, e
  devolva o resultado ao `implementer`.
- **Liberar o worktree antigo**, quando as três condições acima valem.

Faltando alguma das condições, o pedido vai para o humano, mesmo que o `implementer` tenha
dito o contrário.

## Revisões e PR (o que a sessão principal precisa saber)

- Antes do PR, o `implementer` roda três revisões no commit final: `/security-review`,
  `/code-review` e o agente `code-reviewer`, este obrigatório (ADR-0005).
- O hook `.claude/hooks/review_gate.py` só confere os dois skills, o formato do comando que
  cria o PR e se o corpo do PR menciona as revisões exigidas; na parada do `implementer`, ele
  pede que o agente continue (veja "Parada sem PR nem pergunta"). É **trava de
  processo, não barreira de segurança**: o controle real é a aprovação humana do PR na `main`
  protegida. A revisão do `code-reviewer` o humano confere pelo resumo no corpo do PR.
