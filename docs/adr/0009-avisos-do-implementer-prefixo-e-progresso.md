# ADR-0009: Avisos do `implementer` com prefixo de nome e progresso durante a implementação

- **Status:** aceita ("qualquer agente avisa quando algo dá errado" restrito ao `implementer`
  e ao `code-reviewer` pela ADR-0010)
- **Data:** 2026-12-08
- **Issue:** BME-19

## Contexto

A ADR-0004 (decisão 2) fixou os momentos de aviso do `implementer` no `#bme-agentes`: começou a
issue, terminou cada rodada de revisão, parou esperando algo e abriu o PR. Na BME-13 e na
BME-15, o humano não conseguiu acompanhar o `implementer` pelo canal:

- as mensagens do `implementer` não tinham nome e, por saírem logo depois das do
  `code-reviewer` (que começam com "code-reviewer:"), pareceram ser dele;
- entre "começou" e o fim da primeira revisão, não havia nenhuma mensagem (cerca de 7 minutos
  de silêncio);
- numa execução, ele parou depois do `/security-review` sem postar o aviso de parada.

## Decisão

1. Toda mensagem do `implementer` começa com `implementer:`.
2. O `implementer` avisa nestes momentos, uma linha em cada: **peguei** (começou a issue);
   **plano** (depois de ler a issue, o que vai mexer); **pronto para revisar** (implementação
   feita e checagens passando); **revisões** (terminou as revisões, na inicial e em cada
   rodada de correção); **corrigindo** (começou a rodada de correção n, e o que corrige);
   **parou** (qualquer parada antes do PR aberto, com ou sem pergunta, com o motivo); **PR**
   (abriu o PR); e **deu errado**.
3. Nada de aviso por commit ou por comando. Fora desses momentos, não avisa.

Substitui a lista de momentos do `implementer` na ADR-0004 (decisão 2). O resto da ADR-0004
continua: canal, app, momentos do `code-reviewer` e "qualquer agente avisa quando algo dá
errado". Os momentos ficam na definição do `implementer` (`.claude/agents/implementer.md`),
como manda a ADR-0007.

## Alternativas consideradas

- **Manter só os marcos da ADR-0004** — o silêncio entre o início e as revisões continua, e o
  humano não sabe se o agente está trabalhando ou parado.
- **Avisar a cada commit ou comando** — vira ruído, como a ADR-0004 já tinha visto.

## Consequências

- Num caminho sem paradas, o canal mostra: peguei → plano → pronto para revisar → revisões →
  (corrigindo → revisões)* → PR, tudo com prefixo.
- Cada issue gera umas três mensagens a mais do `implementer`.
- Vale conferir numa execução real se a sequência aparece no canal.
- Mudar os momentos ou o formato dos avisos pede uma ADR nova.
