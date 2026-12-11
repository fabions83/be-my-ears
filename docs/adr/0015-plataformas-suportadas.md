# ADR-0015: Plataformas suportadas (macOS em ARM e Linux)

- **Status:** aceita
- **Data:** 2026-12-10
- **Issue:** BME-26

## Contexto

O be-my-ears roda tudo localmente, na máquina do usuário (SPEC §3.4 e §4). Na BME-8, o extra
`models` trouxe o PyTorch e o Demucs. O PyTorch não publica mais wheels para macOS em Intel, e
o Demucs pede numpy < 2 lá. Pôr o marcador de plataforma só no extra não resolveu: o uv ainda
resolve o extra para essa plataforma e esbarra no numpy < 2. Por isso o `pyproject.toml` tirou
o macOS em Intel da resolução (`[tool.uv] environments`), e o projeto inteiro deixou de
instalar nela, não só o extra (ADR-0012).

A ADR-0012 registrou isso como consequência técnica. As revisões da BME-8 pediram que a
escolha fosse confirmada pelo dono e, se ficasse assim, registrada como decisão de plataforma.
O dono confirmou na BME-8 que não precisa do macOS em Intel.

## Decisão

O projeto suporta **macOS em ARM (arm64)** e **Linux**. O macOS em Intel fica fora: nem o
`uv sync` básico instala nele. O CI roda em Linux, em runners hospedados pelo GitHub; o eval
com os modelos roda localmente.

## Alternativas consideradas

- **Manter o macOS em Intel na instalação básica e tirar só o extra `models`.** Rejeitada:
  o uv resolve o extra para todas as plataformas do `environments`, e a resolução falha no
  numpy < 2 do Demucs. Fazer isso funcionar pediria duas resoluções ou um fork do lock, e
  nenhum usuário do projeto precisa dessa plataforma.
- **Fixar um PyTorch antigo, que ainda tem wheel para macOS em Intel.** Rejeitada: prenderia
  o projeto inteiro a uma versão sem suporte só por uma plataforma que ninguém usa.
- **Windows.** Não foi pedido; o projeto não testa nem promete suporte. Partes do código usam
  APIs POSIX (ex.: a trava de arquivo do cache em `be_my_ears.download`).

## Consequências

- O `environments` do `pyproject.toml` e o `uv.lock` valem só para macOS arm64 e Linux.
- Código que depende de POSIX (ex.: `fcntl`) é aceito sem alternativa para Windows.
- Voltar a suportar o macOS em Intel, ou passar a suportar Windows, pede ADR nova.
