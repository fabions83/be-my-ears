# ADR-0017: Ajustes do fluxo com o `implementer` na pasta do workspace

- **Status:** aceita
- **Data:** 2026-12-10
- **Issue:** BME-31

## Contexto

A ADR-0014 pôs o `implementer` na pasta do workspace do Orca, sem `isolation`. As revisões do
PR dela (BME-29) passaram do limite de rodadas, e alguns achados ficaram para a BME-31:

- o `implementer` movia a issue para *In Progress* antes de conferir a branch e a pasta; se
  parasse ali, a issue ficava em andamento sem trabalho;
- "Instruções em dia" deixou de olhar o `git status`, e a sessão principal só se recusava a
  delegar na `main` ou com `HEAD` destacado: uma mudança esquecida ou a branch de outra issue
  só apareciam com o agente já trabalhando;
- a regra do nome da branch (`bme-<n>` seguido de `-` ou do fim do nome) aceitava
  `subme-2-x` na BME-2 e recusava `BME-2-x`;
- a checagem das instruções não valia na retomada: um merge na `main` que mudasse `.claude/`
  com o agente parado passava sem aviso; e um merge da `origin/main` feito pelo humano na
  branch parava o agente, que não reconhecia o commit de merge;
- o hook e as definições dos agentes vêm da própria branch em trabalho, e os docs não diziam
  ao humano que olhasse esse diff com atenção;
- o `record` do `UserPromptSubmit` grava a revisão que o humano digitar na sessão para o
  commit do agente, que está na mesma pasta;
- na BME-29, a trava de permissões recusou o comando de aviso do `code-reviewer`, por ser
  complexo demais para verificar, e o revisor o dividiu em dois, o que a definição dele não
  previa.

## Decisão

1. **Nome da branch.** A branch é a da issue `BME-<n>` quando o nome, sem diferenciar
   maiúsculas, começa com `bme-<n>` ou tem `/bme-<n>`, nos dois casos seguido de `-` ou do
   fim do nome. Na BME-2, valem `bme-2-x`, `BME-2-x` e `agent/bme-2-x`; não valem
   `bme-29-x` nem `subme-2-x`. A regra vale para o `implementer`, para a sessão principal e
   para o `code-reviewer`, que acha a issue pelo nome.
2. **Ordem dos passos do `implementer`.** Ele confere a branch, o `git status` e o
   `git log origin/main..HEAD` antes de mover a issue para *In Progress*. Se parar ali, a
   issue fica no estado em que estava.
3. **Antes de delegar.** Além da `main` e do `HEAD` destacado, a sessão principal não delega
   numa branch que não é a da issue (decisão 1). E confere que `git status --porcelain` vem
   vazio: se não vier, avisa o humano, que decide se commita, descarta ou mantém; o que ele
   mandar manter vai ao `implementer` como restrição, com os arquivos listados, e para ele
   esses arquivos contam como conhecidos: não para por eles, nem os commita ou descarta, e
   eles ficam fora do PR. A lista entra nos dados de retomada. A sessão também passa o SHA do
   `HEAD` ao delegar: os commits até ele (ex.: um merge feito pelo humano) contam como
   conhecidos.
4. **Antes de retomar.** Em toda retomada, inclusive a sem pergunta, a sessão principal
   confere que o `HEAD` é o SHA dos dados de retomada (se não for, pergunta ao humano; a
   exceção é a parada que já listou commits desconhecidos, em que a diferença é esperada e o
   `HEAD` atual vira o SHA novo; sem dados de retomada, essa parte fica de fora), roda
   `git fetch origin` e
   `git diff --name-only HEAD...origin/main -- CLAUDE.md .claude docs/fluxo-agentes.md
   docs/avisos-slack.md scripts/notify_slack.py`. Com arquivos na saída, avisa o humano
   antes de retomar; ele decide se retoma com as instruções da branch ou se atualiza a branch
   antes, por merge (rebase pediria force push). Se o merge mudou `CLAUDE.md` ou `.claude/`,
   a sessão e o agente parado já carregaram a versão antiga: o humano reinicia a sessão, e
   ela retoma com um `implementer` novo, e não com `SendMessage`. Na retomada sem pergunta,
   uma saída com arquivos também vai ao humano.
5. **Atualização da branch pelo humano.** Se o humano atualizou a branch com o agente parado,
   a sessão principal diz isso na retomada e passa o SHA novo: os commits até ele, o de merge
   inclusive, contam como conhecidos para o `implementer`. Ele roda as revisões de novo no
   `HEAD` novo; isso não conta como rodada de correção.
6. **Diff de `.claude/` nos PRs.** Quando o diff mexe em `.claude/` ou no `CLAUDE.md`, o
   `implementer` diz isso na seção "Como revisar" do corpo do PR, e `docs/fluxo-agentes.md`
   pede ao humano que leia essa parte com atenção.
7. **Revisão do humano na mesma pasta.** O hook não muda: a revisão que o humano digitar na
   sessão conta para o commit em que o agente está. É um limite aceito, documentado em
   `docs/fluxo-agentes.md`, com o pedido de não rodar esses skills enquanto o agente
   trabalha. A revisão rodou de fato naquele commit, e o corpo do PR ainda precisa resumir
   os achados.
8. **Aviso do `code-reviewer` em dois comandos.** Se a trava de permissões recusar o comando
   único (`git show ... > <pasta>/notify_slack.py && python3 -I ...`), o `code-reviewer` roda
   as duas partes em comandos separados, nesta ordem, e só roda o script se o `git show`
   saiu com 0. Isso preserva o que a ADR-0010 queria do `&&`: nunca rodar um script vazio.

Sem decisão nova, a mesma issue acerta os docs que ficaram para trás na ADR-0014: os
exemplos de branch perdem o prefixo `agent/`; a ADR-0014 passa a descrever o `record` (alvo
do skill) e o `gate` (`@{push}`) como já funcionam; e as ADRs 0003, 0006, 0007, 0010 e 0011
ganham notas que apontam para as ADRs que as mudaram.

## Alternativas consideradas

- **Ler o hook e o `code-reviewer.md` de `origin/main`** — o comando do hook está em
  `.claude/settings.json`, que também vem da branch: uma branch que quisesse burlar o hook
  mudaria o próprio comando. E as definições dos agentes são carregadas pelo Claude Code da
  pasta do projeto, sem opção de ler outra versão. O ganho seria pequeno, e uma issue que
  mexe no hook deixaria de testá-lo no próprio fluxo. O controle real continua sendo a
  aprovação humana do PR (decisão 6).
- **Tirar o `record` do `UserPromptSubmit`** — a revisão do humano deixaria de valer em
  qualquer sessão, e a mudança no hook pediria testes novos para um caso raro. O limite
  documentado basta, porque a revisão de fato rodou naquele commit.
- **O `implementer` aceitar sozinho um commit de merge da `origin/main`** — exigiria
  conferir os pais do merge e o conteúdo dele; passar o SHA novo pela sessão principal é mais
  simples e mantém o humano como quem decide.
- **Exigir que o nome comece com `bme-<n>`** — recusaria as branches `agent/bme-<n>-...`
  ainda abertas, criadas antes da ADR-0014.

## Consequências

- Uma parada por branch errada ou pasta suja deixa a issue fora de *In Progress*.
- A sessão principal tem duas checagens a mais (pasta limpa e branch da issue) antes de
  delegar, e uma (instruções novas na `main`) antes de retomar; esta última pode pedir uma
  decisão do humano a mais.
- Se o humano mantiver a branch antiga na retomada, o agente segue com as instruções antigas,
  agora com o humano sabendo.
- O comando do aviso do `code-reviewer` continua o mesmo; a divisão em dois só vale quando ele
  é recusado.
