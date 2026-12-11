# ADR-0011: Hook de parada do `implementer` e retomada sem perguntar

- **Status:** aceita (linha de parada, contador e retomada sem perguntar ajustados pela
  ADR-0015; origem do hook mudada pela ADR-0014)
- **Data:** 2026-12-09
- **Issue:** BME-21

## Contexto

O `implementer` encerra a tarefa logo depois do `/security-review`, sem rodar as outras
revisões e sem abrir o PR. Aconteceu na BME-11, BME-14, BME-13/15, BME-18/19, BME-9 e
BME-16/20, mesmo com o `implementer.md` dizendo que "as revisões não encerram a sua tarefa"
(BME-11) e com as definições em dia. A hipótese é que o skill pede que a resposta final
contenha só o relatório, e o agente obedece e encerra o turno. Texto no `implementer.md` não
resolveu.

O Claude Code dispara o evento `SubagentStop` quando um subagente vai encerrar. O hook recebe
o tipo do agente (`agent_type`), o identificador dele (`agent_id`), a última mensagem
(`last_assistant_message`) e o `stop_hook_active`, que vem verdadeiro quando o agente já
continuou por causa de um hook de parada (e continua verdadeiro dali em diante).
Respondendo `{"decision": "block", "reason": ...}`, o hook faz o agente continuar com o motivo
como instrução.

## Decisão

1. **Trava pelo harness (opção A da issue).** Um hook `SubagentStop`, com matcher
   `implementer` em `.claude/settings.json`, roda `review_gate.py stop`. Se a última
   mensagem do `implementer` não tem uma linha que comece (depois de marcas de Markdown) com
   `PR: <link do PR>` (`https://github.com/<dono>/<repo>/pull/<n>`) ou com
   `Dados de retomada`, o hook pede que ele continue do passo em que estava, ou, se parou de
   propósito, que encerre de novo com a pergunta e os dados de retomada. Só o início da linha
   conta: um relatório de revisão que cite essas palavras ou outro PR no meio do texto não
   libera a parada.
2. **Sem loop.** O hook conta os pedidos por agente e por commit, num arquivo em
   `<git-common-dir>/be-my-ears/stops/<agent_id>/<sha do HEAD>`, e pede no máximo três vezes
   no mesmo `HEAD`; depois deixa encerrar. A conta recomeça a cada commit novo (ex.: rodada de
   correção), inclusive depois de uma retomada com `SendMessage`, que mantém o `agent_id`. Os
   arquivos se acumulam ali, como os marcadores das revisões. Um pedido só não bastaria: o
   `stop_hook_active` fica verdadeiro depois do primeiro, e o agente pode parar de novo depois
   do `/code-review`. Sem `agent_id` válido ou fora de um repositório, vale o
   `stop_hook_active` (um pedido só). Sem `last_assistant_message`, ou com erro no hook, ele
   deixa encerrar (falha aberta), ao contrário do `gate`, que falha fechado: prender o agente
   é pior que uma parada a mais.
3. **Retomada prevista (opção C, como reserva).** Se o `implementer` ainda encerrar sem PR e
   sem pergunta, a sessão principal o retoma com `SendMessage`, sem perguntar ao humano
   (`docs/fluxo-agentes.md`, "Parada sem PR nem pergunta").
4. O `implementer.md` passa a pedir a linha `Dados de retomada:` na mensagem final de toda
   parada e a linha `PR: <link>` em toda mensagem final depois de abrir o PR, inclusive nas
   retomadas (ex.: CI vermelho).

Na mesma issue, a pedido do humano, o `record` do hook passa a registrar a revisão feita com
o nome da branch atual como alvo (ex.: `/code-review agent/bme-21-...`). Antes, só a revisão
sem alvo contava, e rodar o skill com a branch como alvo, que é natural para o agente, deixava
o gate bloqueando o PR sem motivo. A revisão com a branch como alvo conta quando o `HEAD` está
nessa branch, o nome dela leva ao `HEAD` (uma tag de mesmo nome em outro commit tem
precedência no git) e `origin/<branch>` não existe ou também está no `HEAD`. Não está
garantido se o skill lê a branch local ou a publicada; com essa condição, as duas são o mesmo
commit. Outro alvo continua sem contar. Limite: o hook olha a cópia local de
`origin/<branch>`, sem rede; se a branch publicada andou sem `git fetch`, o marcador pode
valer para um commit que o skill não leu. No fluxo do `implementer`, só ele publica a branch,
e as revisões vêm antes do push.

## Alternativas consideradas

- **Só texto no `implementer.md`** — já tentado na BME-11; não funcionou.
- **(B) `/security-review` fora do turno do `implementer`** (num subagente ou como último
  passo) — um subagente não tem a ferramenta `Skill` garantida, o marcador do hook é gravado
  no turno de quem chama o skill, e o `/code-review` tem a mesma instrução de "só o
  relatório". Mudar a ordem das revisões também pediria mexer na ADR-0005.
- **Hook que confere se há PR aberto (`gh pr list`)** — depende de rede e de conta do `gh`, e
  ainda precisaria de outro sinal para a parada com pergunta. A última mensagem dá os dois
  sinais sem rede.
- **Bloquear sempre que faltar o PR** — prenderia o agente numa parada legítima com pergunta,
  ou em loop; o contador por agente e as linhas `PR:` e `Dados de retomada` evitam isso.

## Consequências

- A parada depois de uma revisão vira uma continuação automática, sem a sessão principal nem
  o humano. Se o modelo encerrar de novo logo em seguida, a retomada da opção C cobre.
- O hook só reconhece a parada de propósito pelas linhas `PR:` e `Dados de retomada`: uma
  parada legítima sem elas custa uma volta a mais do agente, não um erro. O contrário também
  pode acontecer: um relatório de revisão com uma linha que comece com essas palavras (ex.:
  num diff que mexe neste fluxo) libera a parada. Nesse caso, a retomada da opção C cobre.
- O hook lê campos do evento `SubagentStop` do Claude Code (`agent_type`, `agent_id`,
  `last_assistant_message`, `stop_hook_active`). Se uma versão futura mudar esses campos, o
  hook deixa de bloquear (falha aberta) e a opção C continua valendo.
- Como as definições, o hook vale a partir do checkout da sessão principal (ADR-0006): a
  sessão precisa estar com esta mudança carregada. (Desde a ADR-0014, esse checkout é a pasta
  do workspace do Orca: o hook vem da própria branch em trabalho.)
