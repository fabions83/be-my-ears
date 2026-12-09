# ADR-0005: Foco de cada revisão (`/code-review` caça bugs; `code-reviewer` confere conformidade)

- **Status:** aceita (regras do fluxo movidas do `CLAUDE.md` pela ADR-0007)
- **Data:** 2026-12-08
- **Issue:** BME-15

## Contexto

A ADR-0003 tornou obrigatória a revisão do agente `code-reviewer`, além dos skills
`/security-review` e `/code-review`. Na prática, o `/code-review` e o `code-reviewer` procuravam
bugs no mesmo diff. Na BME-11 isso deu 3 rodadas de correção, com achados repetidos e cada
correção abrindo casos de borda novos. As duas revisões agregam, mas com contextos diferentes:
o `/code-review` roda com o contexto de quem implementou; o `code-reviewer`, com contexto limpo,
só a base, a branch e os docs.

## Decisão

Cada revisão tem um foco:

| | `/code-review` | `code-reviewer` |
| -- | -- | -- |
| Foco | bugs de código: correção, testes, casos de borda | conformidade: SPEC, ADRs, `CLAUDE.md`, privacidade (repo público), clareza do diff para o humano |
| Contexto | o do `implementer` | limpo: só base, branch e docs |
| Trava | hook `review_gate.py` | humano, pelo corpo do PR |

O `code-reviewer` não procura mais bug de código linha a linha. Se vir um bug óbvio de
passagem, ele aponta, mas esse não é o objetivo dele. O `/security-review` não muda: continua
focado em vulnerabilidades. Esta ADR complementa a ADR-0003 e não a substitui.

A ordem recomendada das revisões (`/security-review`, `/code-review`, `code-reviewer`) é
convenção do fluxo (hoje em `.claude/agents/implementer.md`; ADR-0007), e o hook não a
confere. Esta ADR substitui a frase da ADR-0003
(decisão 4) que dizia que a ordem "pode ser trocada sem ADR nova": como qualquer decisão de
processo, mudar a ordem pede ADR nova.

Classificação de burla do hook: uma forma de burlar o `review_gate.py` apontada numa revisão é
burla de trava de processo (`nit`), não bug. Pode ser corrigida nas rodadas livres, mas não
justifica rodada extra, mesmo que seja simples. Isso substitui a exceção anterior do
`CLAUDE.md` ("a menos que seja trivial de corrigir"), que conflitava com o limite de rodadas
do `implementer.md`. A burla que permite algo além de pular a revisão continua contando como
vulnerabilidade.

## Alternativas consideradas

- **Manter as duas caçando bugs** — achados repetidos e rodadas de correção gastas no mesmo
  tipo de problema, sem ninguém olhando com calma para SPEC, ADRs e privacidade.
- **Tirar o `code-reviewer`** — perde a única revisão sem o raciocínio de quem implementou,
  justamente a que melhor percebe quando o diff foge do que está escrito nos docs.
- **Tirar o `/code-review`** — o `code-reviewer`, com contexto limpo, conhece menos o código em
  volta e é pior para casos de borda; e o hook deixaria de ter o que travar.

## Consequências

- Menos achados repetidos entre as revisões; cada rodada de correção tende a ser menor.
- Bugs de código dependem do `/code-review`. Um bug que ele não pegar provavelmente passa pelo
  `code-reviewer`, e cabe ao humano na aprovação do PR.
- "Clareza do PR para o humano" vira clareza do diff (commits, docs e comentários), porque o
  `code-reviewer` roda antes de o PR e o corpo dele existirem.
- Mudar o foco de alguma revisão pede uma ADR nova.
