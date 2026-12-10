# ADR-0004: Avisos dos agentes num canal próprio (`#bme-agentes`), com progresso

- **Status:** aceita (momentos e formato dos avisos do `implementer` substituídos pela
  ADR-0009; regras de aviso movidas do `CLAUDE.md` pela ADR-0007; "qualquer agente avisa"
  e o comando de aviso do `code-reviewer` ajustados pela ADR-0010)
- **Data:** 2026-12-08
- **Issue:** BME-14

## Contexto

A ADR-0003 fez o `implementer` falar com o humano só pelo `#bme-dev`, em quatro momentos fixos
(começou, precisa do humano, abriu o PR, algo deu errado), com a regra "nada de aviso a cada
passo". O `#bme-dev` também recebe as integrações do Linear e do GitHub. Na prática, o humano
não conseguia acompanhar o que o `implementer` e o `code-reviewer` estavam fazendo: entre o
"peguei a issue" e o PR aberto não aparecia nada, e os avisos que apareciam se perdiam no meio
das notificações das integrações.

## Decisão

1. Os agentes avisam num canal só deles, o `#bme-agentes`, pelo mesmo app **be-my-ears
   agente**, com um webhook próprio (item `bme-agentes-webhook` no Keychain). O `#bme-dev` fica
   só com Linear e GitHub. Respostas do humano são lidas nas threads do `#bme-agentes`.
2. Os agentes avisam o progresso, em momentos fixos:
   - `implementer`: começou a issue; terminou cada rodada de revisão (com resumo curto dos
     achados); parou esperando algo (revisão, resposta do humano); abriu o PR.
   - `code-reviewer`: começou a revisar (base, branch e SHA); terminou (veredito e número de
     achados por gravidade).
   - qualquer agente: algo deu errado.
3. Fora desses momentos, não há aviso. As mensagens seguem curtas e com o link da issue ou do
   PR (o `code-reviewer`, que só recebe a base e a branch, cita o `BME-n` tirado do nome da
   branch).

## Alternativas consideradas

- **Manter tudo no `#bme-dev`** — os avisos de progresso, mais frequentes, disputariam espaço
  com as integrações e o canal ficaria difícil de ler.
- **Avisar a cada passo** (cada commit, cada comando de checagem) — vira ruído; o humano quer
  acompanhar marcos, não o log.
- **`code-reviewer` sem avisos** — ele roda em contexto isolado e, sem aviso, o humano não sabe
  que a revisão independente aconteceu até ler o corpo do PR.

## Consequências

- O humano acompanha cada issue pelo `#bme-agentes`, rodada a rodada, sem abrir a sessão.
- O `code-reviewer` passa a ter uma exceção à regra de não falar com a rede: só o script de
  aviso, na versão de `origin/main` (não a da branch em revisão), com a mensagem pelo stdin e
  só a contagem dos achados (o conteúdo fica na resposta).
- Antes do merge, o humano cria o webhook do `#bme-agentes` e o guarda no item
  `bme-agentes-webhook`. Sem o item, o script só avisa no stderr e sai com 0, e nenhum aviso
  chega; os agentes citam isso no retorno à sessão principal.
- Transição: como o `code-reviewer` roda o script de `origin/main`, os avisos dele vão para o
  `#bme-dev` (webhook antigo) até o merge, e continuam indo num checkout cujo `origin/main`
  local não foi atualizado com `git fetch`. Depois do merge e do fetch dos checkouts em uso, o
  webhook antigo (`bme-slack-webhook`) deixa de ser usado; revogá-lo no app do Slack faz um
  checkout desatualizado falhar de forma visível (saída 1) em vez de postar no canal errado.
- "Versão de `origin/main`" quer dizer a ref local: protege contra a branch em revisão, não
  contra quem já executa código na mesma máquina e pode mover a ref.
- Limite da proteção: a definição do `code-reviewer` (`.claude/agents/code-reviewer.md`),
  com o comando de aviso, vem do checkout de quem o chama, não de `origin/main`. Uma branch
  pode, portanto, mudar o próprio comando que ele roda. O controle real é o humano revisar
  toda mudança em `.claude/agents/` no PR, antes do merge na `main` protegida.
- Mudar o canal ou os momentos dos avisos pede uma ADR nova.
