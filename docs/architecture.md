# Arquitetura

> Status: **M1 concluído; M2 a seguir.** Descreve o pipeline previsto na
> [SPEC §6](SPEC.md#6-pipeline-previsto-sujeito-a-adrs). As escolhas de ferramenta e modelo de
> cada etapa são registradas em [ADRs](adr/). Já existem: `eval` (M1a), `separation` (Demucs) e
> `transcription` (Basic Pitch e ByteDance) com os candidatos da M1b, os pesos fixados em
> `be_my_ears.models`, o download verificado em `be_my_ears.download` e a lista de notas em
> `be_my_ears.notes`. A separação e a transcrição do M2 estão na
> [ADR-0012](adr/0012-separacao-e-transcricao-para-o-m2.md); os módulos ainda sem código
> (`ingest`, `analysis`, `notation`, `web`) seguem a divisão sugerida abaixo.

## Visão geral

```
            ┌──────────┐   ┌────────────┐   ┌───────────────┐   ┌──────────┐   ┌──────────┐   ┌────────┐
 link/MP3 → │  ingest  │ → │ separation │ → │ transcription │ → │ analysis │ → │ notation │ → │  web   │
            └──────────┘   └────────────┘   └───────────────┘   └──────────┘   └──────────┘   └────────┘
             yt-dlp,         Demucs           modelo escolhido    tempo, tom,     MIDI +         servidor
             ffmpeg                           via eval            acordes, mãos,  MusicXML       local +
                                                                  quantização     (music21)      página
                                    ▲                 ▲
                                    └──── eval ───────┘  (M1: cenários A e B, F1 de notas)
```

Cada etapa é independente: recebe a saída da anterior e grava a sua num diretório de trabalho
por música. Isso permite rodar, testar e cachear cada etapa
isoladamente, e trocar a implementação de uma etapa sem mexer nas outras.

## Módulos e fronteiras

| Módulo (`be_my_ears.*`) | Responsabilidade | Entrada | Saída | Marco |
|---|---|---|---|---|
| `ingest` | Baixar (YouTube) ou ler o arquivo local e normalizar o áudio | URL ou caminho (MP3, WAV, M4A, FLAC) | Áudio normalizado (WAV) | M2 |
| `separation` | Isolar a parte de teclado do mix, pela interface `Separator` | Áudio normalizado | Stem(s) com o teclado | M1/M2 |
| `transcription` | Converter áudio em notas | Stem | Lista de notas (onset, offset, pitch, velocity) | M1/M2 |
| `analysis` | Tempo, compassos, tonalidade, acordes, divisão de mãos, quantização | Notas + áudio | Notas quantizadas por mão + grade de tempo + acordes | M3 |
| `notation` | Gerar os arquivos de notação | Saída da análise | MIDI + MusicXML | M2/M3 |
| `web` | Servidor local e página: partitura (OSMD), cifra, piano roll e player com time-stretch, sincronizados | MusicXML, MIDI, acordes, áudio | UI em `localhost` | M4 |
| `eval` | Renderizar MIDIs conhecidos em áudio (cenários A e B) e medir F1 de notas com `mir_eval.transcription` ([ADR-0002](adr/0002-dados-do-eval-sintetico.md)) | MIDIs de referência + um `Transcriber` | F1, precisão e revocação por cenário e timbre | M1 |

### Regras de fronteira

- **A lista de notas é o contrato central** (`be_my_ears.notes.Note`: onset, offset, pitch,
  velocity). `transcription` só produz notas, pela interface `Transcriber` (áudio → notas); não
  sabe de compassos nem de mãos. `analysis` não chama modelos de áudio para transcrever.
- **Só `ingest` toca a rede**, e só para baixar o áudio pedido pelo usuário. Nenhuma etapa envia
  áudio para serviços externos (SPEC §4). Exceção: o `eval` baixa os dados de teste fixados no
  manifesto (MIDIs e soundfont), conferidos por SHA-256 ([ADR-0002](adr/0002-dados-do-eval-sintetico.md)),
  e `be_my_ears.models` baixa uma vez os pesos fixados dos modelos, também conferidos por
  SHA-256 ([ADR-0012](adr/0012-separacao-e-transcricao-para-o-m2.md)). Os dois baixam só
  por `be_my_ears.download`, que confere o hash antes de pôr o arquivo no lugar e trava o
  destino para que duas rodadas no mesmo cache não baixem ao mesmo tempo.
- **`web` não processa áudio pesado.** Ela consome os artefatos prontos; a desaceleração é feita
  no player.
- **`eval` usa as mesmas funções do pipeline** que o usuário roda, para que o F1 meça o que vai
  para a tela.
- **Modelos fixados.** Cada etapa com modelo registra nome e versão; mesmo input → mesmo output.
  As bibliotecas dos modelos ficam no extra opcional `models` (`uv sync --extra models`) e só
  são importadas na hora do uso: o CI não as instala.

## Dados locais

- `data/reference/`: áudio das músicas de referência (R1–R5). Ignorado pelo git.
- `data/cache/eval/`: MIDIs, soundfont e trechos do eval, baixados ou gerados pelo `bme-eval`.
  Ignorado pelo git.
- `data/cache/models/`: pesos dos modelos (Demucs, ByteDance), baixados por
  `be_my_ears.models`. Ignorado pelo git.
- O cache (`data/cache/`) pode ser compartilhado entre rodadas do eval (ex.: dois agentes no
  mesmo checkout): downloads e geração dos trechos seguram travas de arquivo (`*.bme-lock`), e
  a segunda rodada espera a primeira.
- Diretórios de trabalho também ficam fora do git (veja `.gitignore`).

## Riscos conhecidos

O principal risco está na fronteira `separation` → `transcription`: synth e órgão tendem a cair
no stem "other" do Demucs, junto com guitarras, e modelos de piano generalizam mal para synth
(SPEC §6). O baseline da M1b confirmou o risco: o stem "piano" do `htdemucs_6s` perde o synth e
o órgão, que ficam no "other" ([ADR-0012](adr/0012-separacao-e-transcricao-para-o-m2.md)).
