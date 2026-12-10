# ADR-0001: Mirar mix com banda desde o início

- **Status:** aceita (meta do cenário B recalibrada para ≥ 0,50 pela ADR-0013)
- **Data:** 2026-12-05
- **Issue:** BME-2

## Contexto

O público do be-my-ears quer a parte de teclado de músicas de rock/pop com banda completa
(SPEC §1 e §3.1). Transcrever teclado num mix com bateria, baixo, guitarra e voz é bem mais
difícil do que transcrever um piano gravado sozinho. Os teclados das músicas de referência são
synth e órgão (SPEC §5.3), que tendem a se misturar com as guitarras na separação de fontes
(SPEC §6).

## Decisão

Mirar **mix com banda** desde o M1, aceitando uma precisão inicial mais baixa.

## Alternativas consideradas

- **Começar por piano solo** e só depois enfrentar o mix com banda. Rejeitada: otimizaria para
  um caso que não é o do usuário. O resultado poderia parecer bom no eval e ainda assim não servir
  para as músicas de referência, além de adiar o principal risco técnico.

## Consequências

- O eval mede os cenários **A (teclado isolado)** e **B (mix com banda)** desde o início
  (SPEC §5.2). Toda mudança no pipeline reporta o delta de F1 nos dois.
- A meta do cenário B (≥ 0,60) é provisória e será recalibrada depois do baseline.
- A escolha de separação e transcrição precisa ser comparada no eval antes de ser fixada,
  incluindo modelos agnósticos a instrumento.
