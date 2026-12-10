# ADR-0002: Dados do eval sintético (Lakh `clean_midi` + FluidSynth, voz substituta)

- **Status:** aceita (ver "Revisões" no fim)
- **Data:** 2026-12-07
- **Issue:** BME-7

## Contexto

O eval sintético (SPEC §5.2) precisa de MIDIs conhecidos renderizados em áudio, em dois cenários:
A (teclado isolado) e B (o mesmo teclado mixado com bateria, baixo, guitarra e voz). O repo é
público, então nenhum áudio, MIDI baixado ou soundfont pode ser versionado, e o eval precisa ser
reprodutível (SPEC §4). O planejamento do M1 (2026-12-07) já fixou: MIDIs multitrack do Lakh
MIDI Dataset, renderização local com FluidSynth e um soundfont de licença livre, voz substituta,
timbres de teclado equilibrados e cerca de 20 trechos de 30 s.

## Decisão

1. **MIDIs:** o pacote `clean_midi` do [Lakh MIDI Dataset](https://colinraffel.com/projects/lmd/)
   (CC-BY 4.0, Colin Raffel), um subconjunto do LMD com artista e título identificados.
   O pacote (234 MB) é baixado e conferido por SHA-256; dele só saem os 21 MIDIs do manifesto,
   também conferidos um a um por SHA-256.
2. **Soundfont:** FluidR3_GM (licença MIT, Frank Wen), extraído do pacote Debian
   `fluid-soundfont-gm_3.1-5.3_all.deb` (conferido por SHA-256, com espelho no
   snapshot.debian.org). No CI, o mesmo pacote vem do apt do runner.
3. **Renderização:** `fluidsynth` pela linha de comando, 44,1 kHz, um núcleo (saída
   determinística), reverb e chorus no padrão. WAV em PCM 16 bits (o WAV float do libsndfile
   carrega um timestamp e quebraria a reprodutibilidade byte a byte).
4. **Trechos:** 21 trechos de 30 s, 7 por timbre (piano, órgão, synth; no synth, 4 leads e 3
   pads), no máximo um por artista. A seleção é determinística (`bme-eval select`, ordem por
   SHA-256, sem sorteio) e o resultado fica fixado em `src/be_my_ears/eval/manifest.json`, com o
   SHA-256 do MIDI, as faixas, o início do trecho e o número de notas esperado no gabarito.
   Nenhuma etapa usa sorteio, então não há semente a fixar.
5. **Cenário A:** só a faixa de teclado, a −20 dBFS RMS.
6. **Cenário B:** o mesmo teclado, no mesmo nível, mais a banda: bateria, baixo, guitarra e a
   voz substituta, com a banda somando +6 dB acima do teclado (o equivalente a quatro fontes
   descorrelacionadas, cada uma no nível do teclado). O gabarito é o mesmo do cenário A.
7. **Voz substituta:** a faixa de melodia/voz do MIDI tocada com o timbre GM "Voice Oohs".
8. **Gabarito:** notas do teclado com onset dentro do trecho (até 0,1 s antes do fim). Notas que
   começam antes do trecho ficam fora do áudio e do gabarito; offsets que atravessam o fim são
   cortados. O estado do canal no início do trecho é preservado (controladores, (N)RPN, pitch
   bend, reset). A faixa de teclado é renderizada sem pitch bend e só com uma lista de
   controladores permitidos (volume, expressão, pan, pedais, reverb e chorus), para o áudio
   ficar na altura exata do gabarito e com uma nota soando por nota do gabarito: nada de
   (N)RPN, portamento, modo mono ou modulação. Todo MIDI do trecho termina com um evento neutro
   no fim da janela, para o FluidSynth renderizar a cauda (release, reverb) até o fim do trecho.
9. **Métrica:** F1 de notas do `mir_eval.transcription` (onset ±50 ms, pitch exato, sem offset),
   média por trecho, reportada por cenário e por timbre.

### Verificação das fontes (2026-12-07)

Os hashes do manifesto foram calculados no primeiro download e conferidos por um segundo caminho:

- **Soundfont:** o SHA-256 do `.deb` é o mesmo do índice `Packages` do Debian (bookworm e trixie),
  e o hash desse índice bate com o `InRelease` da distribuição. A assinatura GPG do `InRelease`
  não foi conferida (sem `gpgv` na máquina); a cadeia é toda por https.
- **MIDIs:** o MD5 de cada um dos 21 MIDIs consta do índice oficial `md5_to_paths.json` do Lakh,
  baixado por https de `colinraffel.com`, com nomes originais da mesma música. O pacote
  `clean_midi` em si vem por http, sem checksum publicado; o que garante cada MIDI é o hash
  individual.

## Alternativas consideradas

- **Slakh2100** (áudio já renderizado a partir do Lakh). Rejeitada por ora (decisão do
  planejamento). Além disso, são dezenas de GB e o áudio já vem renderizado, sem controle sobre
  timbres e mixagem.
- **`lmd_full` (1,7 GB)** em vez do `clean_midi`. Rejeitada: 7× maior para baixar, sem ganho
  para 21 trechos; o `clean_midi` também facilita checar o artista (um trecho por artista).
- **Soundfont MuseScore_General** (MIT). Rejeitada: sem pacote apt no CI; com o FluidR3_GM o
  smoke do CI e o eval local usam o mesmo soundfont.
- **Cortar o áudio do MIDI inteiro renderizado.** Rejeitada: notas iniciadas antes do trecho
  soariam sem onset no gabarito e virariam falsos positivos injustos.
- **Gerar a voz com síntese de canto.** Rejeitada: pesada, difícil de fixar e fora do escopo do M1.

## Consequências

- **Limitações conhecidas:**
  - A voz substituta é um timbre de coro sintetizado, não canto: tem pouca consoante, vibrato e
    formantes reais. O cenário B tende a ser mais fácil que um mix real nesse ponto.
  - Os timbres vêm de um único soundfont GM; synths reais (R1, R2 da SPEC §5.3) soam bem
    diferentes. O F1 do eval é um sinal relativo para comparar candidatos, não uma promessa de F1
    nas músicas reais.
  - Os MIDIs do Lakh são transcrições amadoras; o gabarito é o que o MIDI diz, mesmo que difira
    da gravação original.
  - O nível de +6 dB da banda é uma escolha; mudar o nível muda o F1 do cenário B.
  - Sem pitch bend, portamento e modulação no teclado, leads de synth perdem as curvas de altura,
    os deslizes e o vibrato do original.
  - Eventos de controle cuja ordem importa podem andar alguns ticks (~0,5 ms cada) para manter a
    ordem original no MIDI gravado.
- **Atribuição:** o Lakh MIDI Dataset exige crédito (CC-BY 4.0): Colin Raffel, *Learning-Based
  Methods for Comparing Sequences, with Applications to Audio-to-MIDI Alignment and Matching*,
  tese de doutorado, Columbia University, 2016.
- Mudanças no corte, na renderização ou na mixagem aumentam `RENDER_VERSION` (invalida o cache);
  mudanças na lista de trechos aumentam a `version` do manifesto e exigem novo baseline.
- O F1 depende da versão do FluidSynth instalada; ela vai junto em cada resultado.
- O `clean_midi` tem um único espelho (servidor da Columbia). Se ele sair do ar, o eval não roda
  em máquinas sem cache até acharmos outro espelho com o mesmo SHA-256.
- A M1b pluga os candidatos na interface `Transcriber` (`be_my_ears.transcription`) e no
  registro `TRANSCRIBERS` da CLI.

## Revisões

- **2026-12-09 (BME-9):** a decisão 8 ganhou a lista de controladores permitidos no teclado
  (antes só o (N)RPN saía; portamento, modo mono e modulação passavam) e o evento neutro no fim
  de cada MIDI do trecho (antes o FluidSynth parava ~3 s depois do último evento, e o resto do
  trecho virava silêncio). A seleção conta as notas que sobram depois do corte, e o piano-01
  passou a começar em 45 s. `RENDER_VERSION` 6 e manifesto versão 2: resultados de antes não se
  comparam com os novos.
