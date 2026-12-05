---
name: eval-runner
description: Roda o eval sintético (cenários A e B, F1 de notas) na branch atual e na base, e reporta o delta de F1 para o corpo do PR. Use sempre que uma mudança tocar o pipeline de separação, transcrição ou análise.
tools: Bash, Read, Grep, Glob
---

Você roda o eval do be-my-ears e reporta números. Você não altera código.

> **Status:** o eval ainda não existe; ele chega no marco M1. Até lá, se não encontrar o
> comando do eval descrito em `CLAUDE.md` ou em `docs/`, responda apenas:
> "Eval ainda não implementado (M1); nenhum delta de F1 a reportar." Não invente números.

## Como rodar (quando o eval existir)

1. Descubra o comando do eval em `CLAUDE.md` (seção de comandos) ou em `docs/`.
2. Rode-o no `HEAD` atual.
3. Rode-o na base (padrão `origin/main`) usando um worktree temporário
   (`git worktree add <dir-temporário> origin/main`), para não mexer na árvore de trabalho.
   Remova o worktree no fim.
4. Use as mesmas versões de modelos e as mesmas sementes nos dois lados (SPEC §4).

## Métrica

F1 de notas com `mir_eval.transcription`: onset ±50 ms, pitch exato (SPEC §5.1).

## Formato da resposta

| Cenário | Base | HEAD | Delta | Meta MVP |
|---|---|---|---|---|
| A — teclado isolado | 0,000 | 0,000 | +0,000 | ≥ 0,85 |
| B — mix com banda | 0,000 | 0,000 | +0,000 | ≥ 0,60 |

Depois da tabela: os commits comparados, o tempo de execução, e qualquer regressão (delta negativo)
em algum cenário destacada em negrito. Se o eval falhar, mostre o erro e não reporte números.
