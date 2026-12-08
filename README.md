# be-my-ears

Cole um link do YouTube (ou um arquivo de áudio) de uma música com banda e receba a parte de
teclado transcrita, nota a nota: partitura, cifra e piano roll sincronizados com o áudio.

Tudo roda localmente. Status: marco **M1** em andamento: o eval sintético (cenários A e B, F1 de
notas) já existe; ainda não há transcrição de verdade.

- Especificação: [`docs/SPEC.md`](docs/SPEC.md)
- Arquitetura: [`docs/architecture.md`](docs/architecture.md)
- Decisões: [`docs/adr/`](docs/adr/)
- Como trabalhar no repo: [`CLAUDE.md`](CLAUDE.md)

## Desenvolvimento

Requer [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run pytest
uv run bme-eval run   # eval sintético; precisa do fluidsynth (brew/apt)
```

O eval usa MIDIs do [Lakh MIDI Dataset](https://colinraffel.com/projects/lmd/) (CC-BY 4.0,
Colin Raffel) e o soundfont FluidR3_GM (MIT, Frank Wen), baixados na hora e nunca versionados.
