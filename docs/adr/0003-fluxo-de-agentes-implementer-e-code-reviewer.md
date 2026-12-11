# ADR-0003: Fluxo de agentes (sessão principal delega ao `implementer`; `code-reviewer` obrigatório)

- **Status:** aceita (avisos no Slack substituídos pela ADR-0004; foco das revisões definido
  e frase sobre a ordem delas substituída pela ADR-0005; retomada detalhada pela ADR-0006;
  regras do fluxo movidas do `CLAUDE.md` pela ADR-0007; retomada na pasta do workspace, sem a
  pasta nos dados de retomada, pela ADR-0014)
- **Data:** 2026-12-08
- **Issue:** BME-11 (decisão tomada na BME-10)

## Contexto

O be-my-ears é desenvolvido por agentes, com o humano aprovando cada PR na `main` protegida.
Antes da BME-10, a sessão que conversa com o humano implementava as issues ela mesma, com o
humano acompanhando cada passo, e as revisões antes do PR eram só os skills `/code-review` e
`/security-review`, rodados pela mesma sessão que escreveu o código. Isso tinha dois custos:
o humano era interrompido o tempo todo, e quem revisava já conhecia (e tendia a confirmar) o
raciocínio de quem implementou.

## Decisão

1. A sessão principal **delega toda implementação de issue do time BME ao agente
   `implementer`**, passando só a referência da issue e as restrições do humano. O
   `implementer` vai de ponta a ponta (branch, código, testes, revisões, PR) e fala com o
   humano só pelo `#bme-dev`, em quatro momentos fixos (canal e momentos substituídos pela
   ADR-0004). Quando precisa de uma resposta, encerra
   e devolve a pergunta à sessão principal, com a branch, a pasta do worktree, o SHA do último
   commit e a rodada de revisão; ao ser retomado, continua na mesma branch (e no mesmo
   worktree, se ela já estiver num) e na mesma rodada. (Desde a ADR-0014, o `implementer`
   trabalha na pasta do workspace do Orca: a pasta saiu dos dados de retomada, e não há mais
   worktree próprio.)
2. Além dos dois skills, a revisão do agente **`code-reviewer` é obrigatória** antes de todo
   PR. Ele recebe só a base e a branch pelo nome, nunca o raciocínio de quem implementou, e lê
   o código como está na branch.
3. O `implementer` chama o `code-reviewer` e o `eval-runner` com a ferramenta `Agent`. Se ela
   faltar ou a chamada falhar, a sessão principal faz a chamada e devolve o resultado; isso é
   exceção e fica registrado no PR.
4. Ordem das revisões por convenção: `/security-review`, `/code-review`, `code-reviewer`. Pode
   ser trocada sem ADR nova (frase substituída pela ADR-0005); o hook não a confere. No
   máximo 2 rodadas livres de correção (hoje em `.claude/agents/implementer.md`, "Limite de
   rodadas"; ADR-0007).

## Alternativas consideradas

- **Sessão principal implementa e revisa** (como antes da BME-10) — mantém o humano preso a cada
  passo e a revisão sem contexto independente.
- **Só os skills de revisão, sem `code-reviewer`** — rodam na mesma sessão que escreveu o
  código, com todo o raciocínio dela no contexto.
- **Fazer o hook `review_gate.py` exigir o `code-reviewer`** — a chamada de um subagente não
  deixa um rastro confiável que o hook consiga ler; o hook é trava de processo, e o controle
  real é a aprovação humana. Fica a cargo do humano conferir o resumo no corpo do PR.

## Consequências

- O humano lê o `#bme-dev` e o PR, não cada passo. Perguntas chegam pelo Slack e pela sessão
  principal.
- Cada PR traz o resumo de três revisões; o humano confere a do `code-reviewer` pelo corpo.
- Um agente rodando um skill pode tomar o "responda só com o relatório" do skill como fim da
  tarefa. O `implementer.md` diz explicitamente que as revisões não encerram o trabalho.
- Mudar este fluxo (ex.: tirar o `code-reviewer` ou voltar a implementar na sessão principal)
  pede uma ADR nova.
