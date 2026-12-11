# ADR-0017: resampy 0.4.3 no lugar do teto do setuptools

- **Status:** aceita
- **Data:** 2026-12-10
- **Issue:** BME-33

## Contexto

O Basic Pitch 0.4.0 importa o `resampy`, e o `resampy` 0.4.2 importa o `pkg_resources`, que
saiu do `setuptools` 81. Para contornar isso, a ADR-0012 fixou `setuptools` < 81 no extra
`models`.

Depois, o Dependabot abriu uma atualização de segurança do `setuptools` (PR #14, 80.10.2 →
84.1.0, alertas GHSA-h35f-9h28-mq5c e GHSA-xmj3-9gf7-h52w) e subiu o teto para < 85. Com o
84.1.0 instalado, o import de `basic_pitch.inference` falha (`No module named
'pkg_resources'`), e todo candidato do eval com Basic Pitch para de rodar, inclusive o do M2
(`htdemucs-other+basic-pitch`).

O `resampy` 0.4.3 carrega os filtros com `importlib.resources`, sem `pkg_resources`. O Basic
Pitch 0.4.0 declara `resampy<0.4.3`, mas só chama o `resampy` na sonificação das notas
(`basic_pitch/note_creation.py`), que o projeto não usa; a transcrição não passa por ele.

## Decisão

O `pyproject.toml` força o `resampy` 0.4.3 com `override-dependencies` do uv, por cima do
limite declarado pelo Basic Pitch. O `uv add` não grava overrides, então a linha foi editada
à mão no `pyproject.toml` e o `uv.lock` foi gerado de novo com `uv lock` (exceção ao "só via
`uv add`" do `CLAUDE.md`). O `setuptools` sai do extra `models`: o projeto não depende
mais dele diretamente (ele continua no `uv.lock` como dependência do PyTorch, sem teto). Um
teste do CI (`tests/test_dependencies.py`) falha se o `uv.lock` voltar a ter `resampy` < 0.4.3
ou se o Basic Pitch sair do 0.4.0, a versão em que o uso do `resampy` foi conferido.

## Alternativas consideradas

- **Voltar o teto do `setuptools` para < 81** (o que a ADR-0012 dizia). Rejeitada: desfaz uma
  atualização de segurança, reabre os dois alertas e pede uma configuração do Dependabot para
  ignorar o `setuptools`, que também calaria alertas futuros dele.
- **Trocar ou corrigir o Basic Pitch** (fork, patch no pacote). Rejeitada: mais código para
  manter, para um uso que nem passa pela transcrição.

## Consequências

- O `setuptools` segue as correções de segurança normalmente, e o Dependabot não precisa de
  exceção.
- O override vale contra o que o Basic Pitch declara. Uma versão nova do Basic Pitch faz o
  teste do CI falhar, e quem a trouxer revisa o override (ou o remove, se ela aceitar o 0.4.3).
- O `resampy` não entra no transcritor, e o F1 não mudou: o eval de `htdemucs` "other" + Basic
  Pitch deu os mesmos números da ADR-0012 nos cenários A (0,565) e B (0,358), no total e em
  cada timbre.
- `tests/test_models_local.py` ganhou um teste que importa o `basic_pitch.inference` e
  reamostra com o `resampy` instalado, para pegar localmente uma volta do `pkg_resources`.
