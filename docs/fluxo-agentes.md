# Fluxo de agentes: o que a sessão principal faz

A sessão principal é a que conversa com o humano. Leia este arquivo **antes de delegar uma
issue ao `implementer` e antes de retomar um agente**. O passo a passo da issue até o PR é do
`implementer` e está em `.claude/agents/implementer.md`; os avisos no Slack, em
`docs/avisos-slack.md`. Decisões: ADR-0003, ADR-0005, ADR-0006, ADR-0007, ADR-0011,
ADR-0014, ADR-0015 e ADR-0017.

## Delegar

Cada issue roda num workspace do Orca aberto para ela, e o trabalho acontece na pasta desse
workspace. Para rodar issues em paralelo, o humano abre mais de um workspace. O checkout
principal, na `main`, fica só para conversa e planejamento (ADR-0014).

1. Toda tarefa nasce de uma issue no Linear (time BME). Pediram para implementar uma? A sessão
   principal **delega ao agente `implementer`** e não implementa ela mesma: repassa a
   referência da issue, as restrições que o humano deu e o SHA do `HEAD` da pasta
   (`git rev-parse HEAD`, tirado logo antes de chamar o agente, depois das checagens dos
   passos 2 e 3 e de qualquer atualização que o humano tenha feito), sem plano próprio; os commits até esse SHA (um merge feito pelo
   humano, por exemplo) contam como conhecidos para o agente. No fim, relata ao humano o link
   do PR e o resumo das revisões.
2. Confira a branch com `git branch --show-current`. Se a sessão está na `main`, com `HEAD`
   destacado (a saída é vazia) ou numa branch que não é a da issue, não delegue: peça ao
   humano que abra um workspace do Orca para a issue e delegue de lá. A branch é a da issue
   quando o nome, sem diferenciar maiúsculas, começa com `bme-<n>` ou tem `/bme-<n>`, nos
   dois casos seguido de `-` ou do fim do nome (a mesma regra do `implementer.md`, "Durante";
   ADR-0017).
3. Antes de delegar, confira as instruções e a pasta (veja "Instruções em dia", abaixo).
4. Chame o `implementer` **sem** `isolation`: ele trabalha na pasta da sessão, na branch do
   workspace, e as mudanças aparecem no painel de git do Orca. Um `implementer` por
   workspace: enquanto ele trabalha, a sessão não delega outra issue ali nem mexe na pasta
   (arquivos, branch, `HEAD`). O humano também não deve rodar `/code-review` nem
   `/security-review` nessa sessão enquanto isso: o hook grava a revisão para o commit em que
   o agente está (veja "Revisões e PR").

O `implementer` trabalha de ponta a ponta sem consultar o humano a cada passo e fala com ele
só pelo `#bme-agentes`. Se precisar de uma resposta, avisa no Slack e encerra devolvendo a
pergunta com os **dados de retomada**: a branch, o SHA do último commit dele, a rodada de
revisão em que parou, quais dos avisos "peguei" e "plano" já enviou no Slack (para um
`implementer` novo não repetir nem perder esses avisos) e os arquivos não commitados que o
humano mandou manter, se houver (veja "Instruções em dia").
Commits até esse SHA, e esses arquivos, contam como conhecidos.

## Instruções em dia

As definições dos agentes (`.claude/agents/`), o `CLAUDE.md` e os hooks são lidos da pasta
do workspace, não de `origin/main`. Antes de delegar, a sessão principal roda
`git fetch origin` e confere que o workspace contém a `origin/main` atual:

```sh
git merge-base --is-ancestor origin/main HEAD
```

Saída 0: segue. Qualquer outra: não mexe no workspace e avisa o humano antes de delegar (ele
decide se atualiza a branch ou abre outro workspace). Depois que o humano atualizar, rode a
checagem de novo e veja o que mudou (`git diff --name-only <HEAD anterior> HEAD`): se mudou
`CLAUDE.md` ou `.claude/`, avise que a sessão pode precisar ser reiniciada, porque já carregou
a versão antiga; se mudou `docs/fluxo-agentes.md` ou `docs/avisos-slack.md`, leia-os de novo.

Confira também que a pasta não tem mudança esquecida: `git status --porcelain` precisa vir
vazio. Se não vier, não mexa nela e avise o humano antes de delegar, com a lista: ele decide
se commita, descarta ou mantém. Se ele mandar manter, repasse isso ao `implementer` como
restrição, dizendo quais arquivos são: para o agente, eles passam a contar como conhecidos.

### Antes de retomar

Na retomada, a checagem é outra: atualizar a branch de um agente parado mudaria o `HEAD` que
ele espera encontrar nos dados de retomada. Vale para toda retomada, inclusive a sem pergunta
(veja "Parada sem PR nem pergunta"). Antes de retomar, a sessão confere primeiro que
`git rev-parse HEAD` é o SHA dos dados de retomada. Se não for, e a parada não listou commits
desconhecidos, alguém mexeu na branch durante a parada: ela pergunta ao humano o que houve
antes de retomar. Se a parada listou commits desconhecidos, o `HEAD` diferente é esperado: a
pergunta já foi ao humano, e a sessão retoma passando o `HEAD` atual como SHA novo, se ele
mandou manter esses commits. Sem dados de retomada (parada sem a linha), não há SHA com que
comparar: essa parte fica de fora. Depois, roda `git fetch origin` e confere se a
`origin/main` mudou alguma instrução que a branch ainda não tem:

```sh
git diff --name-only HEAD...origin/main -- CLAUDE.md .claude docs/fluxo-agentes.md docs/avisos-slack.md scripts/notify_slack.py
```

Saída vazia: retoma. Com arquivos: avisa o humano, com a lista, antes de retomar. Ele decide
se retoma assim mesmo, com as instruções da branch, ou se atualiza a branch antes (merge da
`origin/main`, nunca rebase, que pediria force push). Se ele atualizar, a sessão passa ao
agente o SHA novo (veja "Retomar"). Se o merge mudou `docs/fluxo-agentes.md` ou
`docs/avisos-slack.md`, a sessão os lê de novo. Se mudou `CLAUDE.md` ou `.claude/`, a sessão
e o agente parado continuam com a versão que já carregaram: o humano reinicia a sessão, e ela
retoma com um `implementer` novo, com os dados de retomada, e não com `SendMessage`.

## Retomar

A sessão principal repassa a pergunta ao humano e, com a resposta, retoma o `implementer`,
depois da checagem de "Antes de retomar" (em "Instruções em dia", acima):

- De preferência, continua o mesmo agente com `SendMessage`: ele segue com o mesmo contexto.
- Se não der (ex.: a sessão foi reiniciada), chama o `implementer` de novo, sem `isolation`,
  com a resposta e os dados de retomada.

Nos dois casos, o agente trabalha na mesma pasta, a do workspace.

Se o humano atualizou a branch enquanto o agente estava parado (ex.: merge da `origin/main`),
diga isso na retomada e passe o SHA novo (`git rev-parse HEAD`) no lugar do recebido: os
commits até ele, o de merge inclusive, passam a contar como conhecidos. Sem isso, o agente vê
um commit que não reconhece e para de novo.

Uma pergunta sem a linha `Dados de retomada:` também segue este caminho: veja "Parada sem PR
nem pergunta", abaixo.

## Parada sem PR nem pergunta

O `implementer` costumava encerrar logo depois de uma revisão (em geral o `/security-review`),
devolvendo só o relatório dela, sem PR e sem pergunta. O hook `SubagentStop` do
`review_gate.py` pede que ele continue (até três vezes por commit) quando a mensagem final
não tem uma linha começando com `PR: <link>` ou `Dados de retomada:` (ADR-0011). A conta
zera quando ele para de propósito, com uma dessas linhas: a retomada com `SendMessage` no
mesmo commit começa do zero (ADR-0015).

Se ainda assim ele encerrar sem essas linhas, a sessão principal lê a mensagem final:

- **Sem pergunta ao humano** (ex.: só o relatório de uma revisão): ela o retoma com
  `SendMessage`, **sem perguntar ao humano**, salvo se a checagem de "Antes de retomar" listar
  arquivos: aí ela avisa o humano, como lá. Diz que siga do passo em que estava, até o PR
  aberto, e informa a branch e o SHA, que tira da própria pasta do workspace, onde ele
  trabalha (`git branch --show-current` e `git rev-parse HEAD`). Fora o aviso da checagem de
  "Antes de retomar", nada vai para o humano.
- **Com pergunta ao humano**, mesmo sem a linha `Dados de retomada:`: é uma parada com
  pergunta. Ela repassa a pergunta ao humano e retoma o agente com a resposta, como em
  "Retomar". Na dúvida, trate como pergunta.

Limite: depois de três pedidos no mesmo commit, o hook não pede mais até um commit novo, e a
retomada sem perguntar não zera a conta. Se o agente, já retomado assim, encerrar de novo sem
as linhas e sem commit novo, a sessão principal não o retoma sozinha outra vez: pergunta ao
humano (ADR-0015).

## Pedidos que não exigem decisão do humano

O `implementer` chama o `code-reviewer` e o `eval-runner` com a ferramenta `Agent`. Se ela
faltar ou a chamada falhar, ele pede à sessão principal, que atende sozinha e depois o retoma:
chame o subagente com a mesma base e branch, pelo nome (ex.:
"revise origin/main...bme-7-eval-sintetico"), sem o raciocínio de quem implementou, e
devolva o resultado ao `implementer`.

## Revisões e PR (o que a sessão principal precisa saber)

- Antes do PR, o `implementer` roda três revisões no commit final: `/security-review`,
  `/code-review` e o agente `code-reviewer`, este obrigatório (ADR-0005).
- O hook `.claude/hooks/review_gate.py` só confere os dois skills, o formato do comando que
  cria o PR e se o corpo do PR menciona as revisões exigidas; na parada do `implementer`, ele
  pede que o agente continue (veja "Parada sem PR nem pergunta"). É **trava de
  processo, não barreira de segurança**: o controle real é a aprovação humana do PR na `main`
  protegida. A revisão do `code-reviewer` o humano confere pelo resumo no corpo do PR.
- O hook e as definições dos agentes (inclusive a do `code-reviewer`) vêm da pasta do
  workspace, ou seja, da própria branch em trabalho (ADR-0014). Num PR que mexe em
  `.claude/` ou no `CLAUDE.md`, o agente e as revisões rodaram com a versão da branch: o
  humano deve ler essa parte do diff com atenção, antes do resto. O `implementer` avisa isso
  na seção "Como revisar" do corpo do PR (ADR-0017).
- O hook grava a revisão do `/code-review` ou do `/security-review` que o humano digitar na
  sessão para o `HEAD` da pasta, que é o commit do agente. Se ele rodar um desses skills
  enquanto o agente trabalha, a revisão conta para aquele commit como se o agente a tivesse
  rodado. É um limite aceito (ADR-0017): a revisão rodou de fato naquele commit, e o corpo do
  PR ainda precisa resumir os achados.
