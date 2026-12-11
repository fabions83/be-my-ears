# ADR-0006: Retomada do `implementer` e checkout da sessão principal em dia

- **Status:** aceita (exceção do "worktree dedicado à issue", na decisão 1, retirada pela
  ADR-0008; regras movidas do `CLAUDE.md` e checagem do checkout estendida aos docs do fluxo
  pela ADR-0007; decisões 1, 2 e 4 substituídas pela ADR-0014, salvo a parte da decisão 2
  sobre chamar um subagente no lugar do `implementer`; retomada sem perguntar ao humano, na
  parada sem PR nem pergunta, acrescentada pela ADR-0011 e ajustada pela ADR-0015; o que
  conta como conhecido, na decisão 3, ampliado pela ADR-0017)
- **Data:** 2026-12-08
- **Issue:** BME-13

## Contexto

A ADR-0003 diz que, ao ser retomado, o `implementer` continua na mesma branch e no mesmo
worktree. Dois problemas apareceram:

1. **Retomada em loop.** Se a branch está em outro worktree, o `implementer` pedia para ser
   retomado naquela pasta. Mas a sessão principal não escolhe a pasta de um subagente novo: a
   ferramenta `Agent` não recebe cwd, e `isolation: worktree` sempre cria um worktree novo. Como
   o git não deixa a mesma branch em dois worktrees, o agente novo pedia de novo a mesma coisa.
2. **Checkout desatualizado.** As definições dos agentes (`.claude/agents/*.md`) e o
   `CLAUDE.md` são lidos do checkout da sessão principal, não de `origin/main` nem do worktree
   do agente. Na BME-14, a sessão principal estava num checkout parado antes do merge da
   BME-11, e o `implementer` rodou com instruções antigas (parou logo depois do
   `/security-review`, bug que a BME-11 já tinha corrigido).

## Decisão

1. **Retomada.** A sessão principal chama o `implementer` com `isolation: "worktree"`
   (salvo quando ela mesma já está num worktree dedicado à issue; exceção retirada pela
   ADR-0008), nunca no checkout da
   `main`. Ela o retoma, de preferência, continuando o mesmo agente com `SendMessage` (mesmo
   worktree, mesmo contexto). Se não der, chama um `implementer` novo com os dados de
   retomada; se ele pedir, a sessão principal libera o worktree antigo com
   `git worktree remove` (a branch e os commits ficam) e retoma esse mesmo agente novo com
   `SendMessage`, sem criar outro worktree. Ela só remove sem perguntar o worktree de agente
   (em `.claude/worktrees/`) informado nos dados de retomada, limpo e sem trava; qualquer
   outro é pergunta para o humano.
2. **Pedidos sem decisão do humano.** Chamar um subagente no lugar do `implementer`, ou
   liberar um worktree de agente nas condições da decisão 1, não exigem decisão do humano. O
   `implementer` ainda avisa no `#bme-agentes` que parou (ADR-0004), mas diz que o humano não
   precisa fazer nada, e a sessão principal atende o pedido sozinha. Liberar qualquer outro
   worktree é pergunta para o humano.
3. **Trabalho próprio diante de mudança desconhecida.** Se o desconhecido é uma mudança não
   commitada e fora do índice, o `implementer` commita o que é seu como `WIP:` (só os seus
   arquivos, adicionados e commitados pelo caminho) e deixa intacto o resto, para não
   confundir o próprio trabalho com o desconhecido na retomada. Arquivo misto fica de fora e
   vai para o humano decidir. Se o desconhecido é um commit, ou já está no índice, ele não
   commita nada e informa o SHA do último commit seu, para que o desconhecido não passe a
   contar como dele.
4. **Checkout em dia.** Antes de delegar uma issue, e antes de retomar um agente depois de um
   merge, a sessão principal roda `git fetch origin` e compara o `HEAD` com `origin/main`.
   Em dia, segue. Na `main`, atrás e sem mudanças locais, faz fast-forward. Em qualquer outro
   caso (outra branch, mudanças locais, commits na `main` fora de `origin/main`), não mexe no
   checkout e avisa o humano antes de delegar.
   Se o fast-forward mudou `CLAUDE.md` ou `.claude/`, também avisa: a sessão já carregou a
   versão antiga e pode precisar ser reiniciada.

## Alternativas consideradas

- **Deixar o `implementer` trabalhar de fora no worktree indicado** (`git -C`, `cd` a cada
  comando) — o hook `review_gate.py` e as revisões valem para a pasta da sessão, não para a
  pasta indicada; o gate conferiria o `HEAD` errado.
- **Ler as definições dos agentes de `origin/main`** — o Claude Code as carrega dos arquivos do
  checkout da sessão; mudar isso exigiria mudar como a sessão é iniciada, e a checagem com
  `git fetch` resolve o caso comum.
- **Sempre avisar o humano antes de liberar um worktree** — interrompe o humano por uma ação
  mecânica e reversível (a branch fica); só o caso com mudanças ou trancado pede decisão.

## Consequências

- A retomada não entra mais em loop: ou continua o mesmo agente, ou libera a branch para o
  agente novo.
- A sessão principal passa a ter duas tarefas mecânicas: manter o checkout em dia e liberar
  worktrees limpos.
- Um worktree removido perde arquivos ignorados pelo git (ex.: `.venv`, `data/cache/`); o
  agente novo os recria.
- Mudar a forma de retomar ou a checagem do checkout pede uma ADR nova.
