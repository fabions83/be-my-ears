# ADR-0015: Ajustes do hook de parada do `implementer`

- **Status:** aceita
- **Data:** 2026-12-10
- **Issue:** BME-24

## Contexto

A BME-21 criou o hook `SubagentStop` do `implementer` (`review_gate.py stop`, ADR-0011). As
revisões dela passaram do limite de rodadas, e alguns achados ficaram para a BME-24:

- a linha de parada aceitava `Dados de retomada` sem os dois-pontos que o `implementer.md`
  pede, e linhas de diff citadas num relatório (contexto ` ...` ou removida `-...`); e não
  aceitava formas próximas da linha do PR (`PR aberto:`, `PR #12:`, `Link do PR:`);
- o contador por agente e por commit não recomeçava numa retomada com `SendMessage` no mesmo
  commit: depois de três pedidos, o hook não pedia mais naquele `HEAD`;
- `docs/fluxo-agentes.md` não dizia de onde a sessão principal tira a branch e o SHA para
  retomar sem perguntar, nem separava a parada sem dados que ainda assim traz uma pergunta.

A issue pedia também para verificar o `cwd` do evento `SubagentStop`. Se fosse o da sessão
principal, e não o da pasta do `implementer`, o contador por `HEAD` não recomeçaria a cada
commit. Os contadores gravados nas BME-8, BME-25 e BME-29, que rodaram com `isolation:
"worktree"` (ADR-0008), estão nos commits da branch do agente, um arquivo por rodada: o `cwd`
do evento é a pasta do `implementer`. Com a ADR-0014, o agente trabalha na pasta da sessão,
e a pergunta deixa de fazer diferença.

## Decisão

1. **Linha de parada.** Conta a linha que começa, sem recuo, com `Dados de retomada:` (os
   dois-pontos são obrigatórios) ou com a linha do PR seguida do link
   (`https://github.com/<dono>/<repo>/pull/<n>`). Antes dela, valem só marcas de Markdown:
   citação (`>`), título (`#` e espaço), item de lista (`-`, `*` ou número, seguido de um
   espaço só, não TAB), ênfase e crase; título e item de lista podem vir juntos. Uma linha que começa
   com espaço, com `+` ou com `-` colado no texto ou seguido de mais de um espaço, como numa
   linha de diff, não conta.
2. **Formas da linha do PR.** Valem `PR:`, `PR aberto:`, `PR #<n>:` e `Link do PR:`. O
   `implementer.md` continua pedindo `PR: <link>`; as outras formas evitam uma volta a mais
   do agente quando ele escreve de outro jeito, sem abrir espaço para o texto corrido de um
   relatório.
3. **Contador zerado na parada de propósito.** Quando a mensagem traz uma das linhas, o hook
   apaga o contador daquele agente naquele `HEAD`. A parada de propósito encerra o turno; a
   retomada com `SendMessage` no mesmo commit começa do zero. Não há evento que marque o
   início de um turno retomado; zerar no fim do turno anterior tem o mesmo efeito no caso
   comum.
4. **`agent_id`.** O identificador precisa casar inteiro com `[\w-]{1,128}`, só ASCII
   (`re.fullmatch`): o `$` do Python aceitava um `\n` no fim.
5. **Retomada sem perguntar, só sem pergunta.** Se o `implementer` encerra sem as linhas, a
   sessão principal só o retoma sem perguntar ao humano quando a mensagem não traz pergunta
   para ele; a branch e o SHA vêm da pasta do workspace, onde o agente trabalha (ADR-0014).
   Com pergunta, mesmo sem `Dados de retomada:`, é parada com pergunta; na dúvida, também.
   Se o agente, já retomado assim, encerra de novo sem as linhas e sem commit novo, a sessão
   principal pergunta ao humano em vez de retomar outra vez: o hook pode já ter gastado os
   três pedidos naquele commit.

Na mesma issue, o `gate` passa a ler o nome da branch com `current_branch()`, sem
`symbolic-ref --short`, que vira `heads/<nome>` quando há uma tag de mesmo nome. Antes, nesse
caso, o gate procurava `origin/heads/<nome>`, que não existe, e não conferia se a branch
publicada estava no `HEAD`.

## Alternativas consideradas

- **Aceitar só `PR: <link>`** — mais estrito, mas uma parada legítima com `PR aberto: <link>`
  custaria uma volta a mais do agente, sem ganho: o link do PR é o que distingue a linha.
- **Contar só por `agent_id`, com limite maior** — era a saída se o `cwd` do evento fosse o
  da sessão principal. Não é (veja o Contexto), e o contador por commit dá mais pedidos a
  cada rodada de correção.
- **Só documentar o contador na retomada** — deixaria a retomada com `SendMessage` no mesmo
  commit sem o hook; zerar na parada de propósito resolve com uma linha.

## Consequências

- Uma linha `Dados de retomada` sem dois-pontos, ou recuada, passa a custar uma volta a mais
  do agente.
- Continua sem zerar o contador a retomada depois de uma parada sem as linhas (a opção C da
  ADR-0011): se o agente gastou os três pedidos naquele commit, o hook não pede de novo até
  um commit novo. A sessão principal retoma uma vez e, se ele parar de novo sem commit novo,
  pergunta ao humano (decisão 5).
- Um relatório com uma linha que começa, sem recuo, com `PR: <link>` ou `Dados de retomada:`
  ainda libera a parada (limite da ADR-0011). O mesmo vale para a remoção, citada num diff, de
  uma linha dessas recuada de um espaço (`- PR: <link>`), igual a um item de lista. Nesse
  falso positivo, o hook também zera o contador daquele commit.
