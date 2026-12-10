# ADR-0013: Meta MVP do cenário B recalibrada para ≥ 0,50

- **Status:** aceita
- **Data:** 2026-12-09
- **Issue:** BME-27

## Contexto

A SPEC §5.2 fixava a meta MVP do cenário B (mix com banda) em F1 de notas ≥ 0,60, como meta
provisória, a ser recalibrada depois do baseline (ADR-0001). A meta do cenário A (teclado
isolado) é ≥ 0,85.

O baseline da BME-8 (ADR-0012, tabela "Baseline") não chegou a 0,60 no B com nenhuma
combinação de separação e transcrição. O melhor B foi 0,362 (`htdemucs` "other" + ByteDance),
e a combinação escolhida para o M2 (`htdemucs` "other" + Basic Pitch) fez 0,358. No cenário A,
essa combinação fez 0,565.

O PR da BME-8 propôs baixar a meta MVP do B para ≥ 0,50, cerca de +0,14 sobre o baseline. O
ganho viria de três frentes já apontadas na ADR-0012: os limiares do Basic Pitch, o órgão (o
pior timbre, ≈ 0,24 até no cenário A) e a separação em cascata ou a combinação de stems
(SPEC §8).

## Decisão

A meta MVP do cenário B passa a ser **F1 de notas ≥ 0,50**. A meta do cenário A continua
≥ 0,85. A decisão é do dono do projeto (2026-12-09), que aprovou a proposta do PR da BME-8 e a
registrou na issue BME-27; a SPEC §5.2 foi atualizada.

## Alternativas consideradas

- **Manter ≥ 0,60.** Não aprovada: a meta provisória foi feita para ser recalibrada com o
  baseline, que ficou em 0,36.
- **Meta intermediária do M5 (≥ 0,45), também sugerida no PR da BME-8.** Não entra na SPEC:
  a decisão do dono cobre só a meta MVP. Pode virar meta do M5 numa decisão própria.
- **Rever a meta do cenário A**, que o PR da BME-8 deixou em aberto. Fora desta decisão: o
  dono manteve ≥ 0,85.

## Consequências

- O M5 (iteração guiada por eval) mira ≥ 0,50 no cenário B, partindo dos pontos da ADR-0012.
- O eval e o pipeline não mudam: só a meta.
- Os números são do soundfont GM do eval (ADR-0002). Nas músicas reais, o F1 tende a ser
  menor; a aceitação real (SPEC §5.3) continua sendo o critério final.
- As ADR-0001 e ADR-0012 citam a meta antiga (≥ 0,60); o status delas aponta para esta ADR.
- A tabela de resposta do `eval-runner` (`.claude/agents/eval-runner.md`) passa a mostrar
  ≥ 0,50 como meta MVP do cenário B.
