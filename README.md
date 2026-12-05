# be-my-ears

Cole um link do YouTube (ou um arquivo de áudio) de uma música com banda e receba a parte de
teclado transcrita, nota a nota: partitura, cifra e piano roll sincronizados com o áudio.

Tudo roda localmente. Status: marco **M0** (harness do repositório). Ainda não há código de produto.

- Especificação: [`docs/SPEC.md`](docs/SPEC.md)
- Arquitetura: [`docs/architecture.md`](docs/architecture.md)
- Decisões: [`docs/adr/`](docs/adr/)
- Como trabalhar no repo: [`CLAUDE.md`](CLAUDE.md)

## Desenvolvimento

Requer [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run pytest
```
