# be-my-ears — Especificação do Produto

> Status: **v1.3 — aprovada** (2026-12-10).
> Este documento é o contrato que os agentes recebem. Se algo não está aqui, não é requisito.

## 1. Problema

Tecladistas amadores que não tiram música de ouvido querem colar um link do YouTube
(ou um MP3) de uma música com banda e receber a parte de teclado transcrita — nota a nota —
de forma que consigam estudar e tocar.

## 2. Usuário

Tecladista amador, uso individual, rodando tudo localmente na própria máquina.
Lê partitura com alguma dificuldade; usa cifra e piano roll com facilidade.

## 3. Escopo

### 3.1 Entrada
- Link do YouTube **ou** arquivo de áudio local (MP3, WAV, M4A, FLAC).
- Foco: **rock/pop com banda completa** (voz, guitarra, baixo, bateria, teclados).
- "Teclados" inclui **piano, órgão e sintetizadores** (pads, leads) — não só piano acústico.

### 3.2 Saída (na tela, sincronizada com o áudio)
1. **Partitura** em pauta dupla (mão direita / mão esquerda).
2. **Cifra** — acordes por compasso.
3. **Piano roll** (estilo "cascata"), com cursor seguindo o áudio.
4. Os três sincronizados com a reprodução.

### 3.3 Recursos de estudo
- **Obrigatório:** desacelerar sem mudar o tom (50–100%).
- **Desejável (pós-MVP):** loop de trecho, transposição, exportar MIDI / MusicXML.

### 3.4 Interface
Aplicação web local (servidor Python + página em `localhost`). Sem contas, sem nuvem.

### 3.5 Fora de escopo
- Transcrever outros instrumentos (guitarra, baixo, voz).
- Uso multiusuário, deploy em servidor, app mobile.
- Identificar o timbre/patch do synth original.

## 4. Requisitos não-funcionais

| Requisito | Meta |
|---|---|
| Tempo de processamento | ≤ 5 min para uma música de ~4 min na máquina local |
| Privacidade | Todo processamento local; nada de áudio enviado a serviços externos |
| Direitos autorais | Áudio de referência **nunca** é commitado (repo público). Fica em diretório local ignorado pelo git |
| Reprodutibilidade | Versões de modelos fixadas; mesmo input → mesmo output |

## 5. Critérios de sucesso

### 5.1 Métrica principal
**F1 de notas** (onset ±50 ms, pitch exato; `mir_eval.transcription`) da parte de teclado.

### 5.2 Eval sintético (automático, roda no CI/local)
MIDIs conhecidos renderizados em áudio, com dois cenários:

| Cenário | Descrição | Baseline do M2 (ADR-0012) | Meta MVP |
|---|---|---|---|
| A — teclado isolado | piano, órgão e synth sintetizados sozinhos | 0,565 | ≥ 0,85 |
| B — mix com banda | o mesmo teclado mixado com bateria, baixo, guitarra e voz | 0,358 | ≥ 0,50 |

O baseline é o da combinação escolhida para o M2 (`htdemucs` "other" + Basic Pitch,
ADR-0012). A meta MVP do cenário B foi recalibrada com ele, de ≥ 0,60 para ≥ 0,50 (ADR-0013).
Toda mudança no pipeline deve reportar o delta de F1 nos dois cenários no PR.

### 5.3 Aceitação real (manual, pelo dono)
Músicas de referência (áudio local, não versionado):

| # | Música | Parte de teclado | Gabarito (vídeo) |
|---|---|---|---|
| R1 | Faith No More — *Falling to Pieces* | synth/órgão | [Faith No More — Falling to Pieces (cover)](https://www.youtube.com/watch?v=hYNGzeudohc) |
| R2 | Van Halen — *Love Walks In* | pads/leads de synth | [Van Halen — Love Walks In (cover)](https://www.youtube.com/watch?v=fst9xeyiv4k) |
| R3 | Faith No More — *Evidence* | mix de piano e synth | [Faith No More — Evidence (cover)](https://www.youtube.com/watch?v=DVJjqqhjQGg) |
| R4 | Bon Jovi — *Livin' on a Prayer* | maioria synth | [Bon Jovi — Livin' on a Prayer (cover)](https://www.youtube.com/watch?v=HLEzweOLDBo) |
| R5 | Journey — *Don't Stop Believin'* | mix de piano e synth | [Journey — Don't Stop Believin' (cover)](https://www.youtube.com/watch?v=N2rdpyFg11A) |

Os gabaritos em vídeo são covers de teclado: não cobrem necessariamente a música inteira, mas
ficam bem próximos do original. Servem de referência visual e auditiva para a aceitação manual,
não de gabarito nota a nota. O áudio dos vídeos e das músicas nunca entra no repo.

Critério: o dono consegue reconhecer e tocar a parte de teclado a partir da tela,
corrigindo no máximo pequenos erros. Avaliação registrada em `docs/retros/`.

## 6. Pipeline previsto (sujeito a ADRs)

```
YouTube/MP3 → yt-dlp/ffmpeg → separação de fontes (Demucs) → transcrição (modelo a escolher via eval)
           → análise (tempo, tonalidade, acordes, divisão de mãos, quantização)
           → MIDI + MusicXML (music21) → UI web (OSMD + piano roll + player com time-stretch)
```

**Risco técnico principal:** synth e órgão tendem a cair no stem "other" do Demucs, misturados com
guitarras; e modelos de transcrição de piano (ex.: ByteDance/MAESTRO) generalizam mal para synth.
Alternativas como Basic Pitch (agnóstico a instrumento) devem ser comparadas no eval antes de decidir.

## 7. Marcos

| Marco | Entrega |
|---|---|
| M0 | Harness: repo, CLAUDE.md, agentes, hooks de review, CI, docs |
| M1 | Eval harness (cenários A e B) + baseline dos candidatos de separação/transcrição |
| M2 | Pipeline CLI ponta a ponta: link → MIDI |
| M3 | Análise musical: tempo, compassos, acordes, mãos → MusicXML |
| M4 | UI web: partitura + cifra + piano roll + player com desaceleração |
| M5 | Iteração de qualidade guiada por eval + aceitação com R1–R5 |

## 8. Questões em aberto
- Gabarito nota a nota (partitura/cifra/MIDI) das músicas de referência, se for preciso além dos vídeos.
- Qual stem usar quando o teclado está no 'other': o M2 usa o 'other' do `htdemucs` (ADR-0012); fica em aberto separar em cascata ou combinar stems (M5).
- Como tratar pads sustentados longos na partitura (legibilidade vs. fidelidade).
