# ADR-0012: Demucs `htdemucs` (stem "other") + Basic Pitch para o M2

- **Status:** aceita (proposta de recalibrar a meta do cenário B decidida pela ADR-0013; teto do
  `setuptools` substituído pela ADR-0017)
- **Data:** 2026-12-09
- **Issue:** BME-8

## Contexto

O M1 compara as combinações de separação e transcrição no eval sintético antes de fixar o
pipeline (SPEC §6 e §7, ADR-0001). Os candidatos da BME-8 são:

- **Separação:** nenhuma (o mix direto); Demucs `htdemucs`, stem "other"; Demucs
  `htdemucs_6s`, stem "piano".
- **Transcrição:** Basic Pitch, agnóstico a instrumento; o modelo de piano da ByteDance
  (`piano_transcription`, checkpoint "Note_pedal").

O risco principal da SPEC §6 é o synth e o órgão caírem no stem "other", junto com as
guitarras, e os modelos de piano generalizarem mal para synth. As músicas de referência
(SPEC §5.3) são quase todas synth e órgão.

### Baseline (eval sintético, manifesto versão 2, 21 trechos de 30 s, 7 por timbre)

F1 de notas (onset ±50 ms, pitch exato, média por trecho). No cenário A a separação não se
aplica: na comparação, só os transcritores rodam lá. A combinação escolhida também foi medida no A
(última linha), porque é ela que o pipeline e o eval do M2 rodam nos dois cenários. O tempo é a
média por trecho de 30 s (separação + transcrição, CPU, sem contar a carga do modelo; o primeiro
trecho de cada rodada inclui o aquecimento do runtime).

| Combinação | Cenário | Todos | Piano | Órgão | Synth | Tempo (s) |
|---|---|---|---|---|---|---|
| Basic Pitch | A | 0,566 | 0,799 | 0,237 | 0,662 | 0,2 |
| ByteDance | A | **0,630** | **0,979** | 0,235 | **0,676** | 4,9 |
| Basic Pitch | B | 0,249 | 0,393 | 0,120 | 0,235 | 0,2 |
| ByteDance | B | 0,296 | 0,530 | 0,140 | 0,217 | 5,5 |
| `htdemucs` "other" + Basic Pitch | B | 0,358 | 0,515 | **0,196** | **0,362** | 8,7 |
| `htdemucs` "other" + ByteDance | B | **0,362** | **0,601** | 0,164 | 0,320 | 17,3 |
| `htdemucs_6s` "piano" + Basic Pitch | B | 0,236 | 0,484 | 0,075 | 0,150 | 9,7 |
| `htdemucs_6s` "piano" + ByteDance | B | 0,206 | 0,522 | 0,066 | 0,032 | 17,0 |
| `htdemucs` "other" + Basic Pitch | A | 0,565 | 0,799 | 0,237 | 0,659 | 6,9 |

Versões: `basic-pitch` 0.4.0 (modelo ONNX), `demucs` 4.1.0, `piano-transcription-inference`
0.0.6, `torch` 2.15.0, `onnxruntime` 1.32.0, `librosa` 1.0.1, FluidSynth 2.6.3, Python 3.12.

### O que os números mostram

- **O risco da SPEC §6 se confirma.** O stem "piano" do `htdemucs_6s` perde quase todo o synth
  (F1 0,150 e 0,032) e o órgão (0,075 e 0,066): esses timbres caem no "other". Com o stem
  "piano", o resultado fica abaixo do mix direto, sem separação.
- **O stem "other" do `htdemucs` ajuda os dois transcritores** no cenário B (+0,11 no Basic
  Pitch, +0,07 na ByteDance), apesar de vir junto com a guitarra.
- **Piano × synth e órgão.** A ByteDance ganha com folga no piano (0,979 no A), mas, depois da
  separação, perde para o Basic Pitch no synth (0,320 × 0,362) e no órgão (0,164 × 0,196). No
  total do B, as duas combinações com "other" empatam (0,362 × 0,358, diferença de 0,004 em
  21 trechos).
- **No cenário A, a separação não custa F1:** `htdemucs` "other" + Basic Pitch dá 0,565, contra
  0,566 do Basic Pitch sozinho.
- **O órgão é o pior timbre em todos os candidatos**, até no cenário A (≈ 0,24), com precisão
  baixa (0,16 e 0,18): os transcritores inventam notas no órgão GM, rico em harmônicos.
- **Tempo:** com Basic Pitch, uma música de 4 min (8 trechos de 30 s) leva cerca de 70 s na CPU;
  com a ByteDance, cerca de 140 s. Os dois cabem na meta de 5 min (SPEC §4), sem a análise
  musical do M3.

## Decisão

O M2 usa **Demucs `htdemucs`, stem "other", seguido do Basic Pitch** (modelo ONNX do pacote).

Com o F1 total empatado no cenário B, o critério de desempate é o usuário: as músicas de
referência são synth e órgão, e é nesses timbres que o Basic Pitch ganha. Ele também é cerca de
duas vezes mais rápido no pipeline e não depende de um modelo treinado só em piano.

### Como os candidatos rodam (vale para o M2)

- As bibliotecas ficam num extra opcional, `uv sync --extra models`. A instalação padrão e o CI
  não as instalam e não baixam pesos; o CI segue só com o smoke do eval.
- Os pesos do Demucs e da ByteDance são baixados uma vez para `data/cache/models/` (no eval, a
  pasta `models` ao lado do `--data-dir`, ou `--models-dir`; ignorado pelo git) e conferidos
  por SHA-256 (`be_my_ears.models`). Na escolha dos hashes, os 8 primeiros
  dígitos do SHA-256 dos pesos do Demucs bateram com os do nome oficial do arquivo, e o MD5 do
  checkpoint da ByteDance bateu com o publicado no Zenodo. Os pesos do Basic Pitch vêm dentro do pacote, fixado pelo `uv.lock`.
- Tudo roda local, na CPU. O Demucs roda sem `shifts` (o deslocamento aleatório que o CLI dele
  aplica por padrão), para que o mesmo áudio gere o mesmo stem (SPEC §4).
- O Basic Pitch 0.4.0 pede TensorFlow < 2.15.1, que não tem wheel para o Python 3.12. O
  `pyproject.toml` tira da resolução os runtimes TensorFlow, Core ML e TFLite
  (`exclude-dependencies`) e usa o modelo ONNX que vem no pacote, com o `onnxruntime`. É o
  mesmo modelo do artigo, em outro formato; não é troca de candidato.
- O PyTorch não publica mais wheels para macOS em Intel, e o Demucs pede numpy < 2 lá. O
  `pyproject.toml` tira o macOS em Intel da resolução (`environments`), e isso vale para o
  projeto inteiro, não só para o extra: pôr o marcador só nas dependências do extra não
  resolveu (o uv ainda resolve o extra para essa plataforma e esbarra no numpy < 2). Nela, nem
  o `uv sync` básico instala.
- O `resampy`, usado pelo Basic Pitch, ainda importa o `pkg_resources`, que saiu do
  `setuptools` 81. O extra fixa `setuptools` < 81 (substituído pela
  [ADR-0017](0017-resampy-sem-pkg-resources.md): o projeto força o `resampy` 0.4.3).

## Alternativas consideradas

- **`htdemucs` "other" + ByteDance.** Empata no total do B (0,362) e ganha no piano. Rejeitada
  por perder no synth e no órgão, os timbres das músicas de referência, e por levar o dobro do
  tempo. Continua registrada na CLI do eval para comparação.
- **`htdemucs_6s`, stem "piano".** Rejeitada: o stem não carrega synth nem órgão, e fica abaixo
  do mix direto.
- **Sem separação.** Rejeitada: perde 0,07 a 0,11 de F1 no cenário B.
- **Basic Pitch com TensorFlow ou Core ML.** Sem TensorFlow compatível com o Python 3.12; o
  Core ML só existe no macOS e daria resultados diferentes entre plataformas.

## Consequências

- O M2 monta o pipeline com `DemucsSeparator("htdemucs", "other")` e `BasicPitchTranscriber`,
  pelas interfaces `Separator` e `Transcriber`; o eval já mede a mesma combinação
  (`bme-eval run --transcriber htdemucs-other+basic-pitch`).
- Nenhum candidato chega às metas do MVP (A ≥ 0,85, B ≥ 0,60). O melhor B é 0,36 e o melhor A
  é 0,63. A recalibração da meta do cenário B fica como proposta no PR da BME-8; mudar a SPEC
  exige aprovação do dono.
- Pontos para o M5 (iteração guiada por eval): o órgão, que é o pior timbre em todos os
  candidatos; os limiares do Basic Pitch (os padrões do pacote); separar em cascata ou combinar
  stems quando o teclado está no "other" (SPEC §8).
- Os pesos do Demucs (`.th`) são pickles do PyTorch e só são carregados depois de conferido o
  SHA-256. O checkpoint da ByteDance é carregado com `weights_only` (padrão do PyTorch ≥ 2.6).
- As bibliotecas dos modelos não têm tipos completos e ficam fora do CI; o código as importa por
  `require` (`ModuleType`) e converte logo o que sai delas para tipos do projeto (`Note`, arrays
  do numpy). É uma exceção consciente ao "sem `Any` solto" do `CLAUDE.md`, limitada aos três
  adaptadores (`separation/demucs.py`, `transcription/basic_pitch.py` e
  `transcription/bytedance.py`); os testes locais com os modelos (`tests/test_models_local.py`)
  cobrem o que o pyright não vê.
- Os números valem para o soundfont GM do eval (ADR-0002): synths reais soam diferente. O F1 é
  um sinal para comparar candidatos, não uma promessa nas músicas reais.
- O tempo medido depende da máquina e da carga dela na hora; é indicativo.
- Mudar a versão de um pacote de modelo ou os pesos exige um novo baseline; as versões vão no
  `context` de cada resultado do eval.

## Revisões

- **2026-12-10 (BME-26, BME-30):** o macOS em Intel virou decisão de plataforma na
  [ADR-0016](0016-plataformas-suportadas.md). O eval passou a aquecer o transcritor uma vez,
  sem medir, antes da rodada: o tempo médio de rodadas novas não inclui o aquecimento do
  runtime e sai um pouco menor que o da tabela acima, sem mudança no pipeline. O F1 não muda.
- **2026-12-10 (BME-33):** o teto do `setuptools` < 81 deu lugar ao `resampy` 0.4.3, forçado
  por `override-dependencies`, que não usa o `pkg_resources`
  ([ADR-0017](0017-resampy-sem-pkg-resources.md)). O transcritor não usa o `resampy`: o eval de
  `htdemucs` "other" + Basic Pitch deu os mesmos F1 da tabela acima, no total e em cada timbre
  (A 0,565 e B 0,358).
