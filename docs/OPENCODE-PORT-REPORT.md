# Relatório do port para OpenCode V2

**Data:** 2026-11-26 — atualizado em 2026-11-28
**Repositório:** `Senhorfeudal/Claude-Code-Game-Studios-2`  
**Workspace:** `/root/projects/Home`  
**Base upstream preservada:** `43e1952` (`fix(agents): return questions to the orchestrator across all roles`)

## 1. Objetivo

Tornar o template Senhorfeudal Game Studios operacional no OpenCode V2 sem
modificar a fonte de verdade Claude Code (`.claude/`), e testar as 83 skills de
forma headless para encontrar falhas reais de portabilidade.

A estratégia foi adicionar uma camada adaptadora em `.opencode/`: wrappers de
skills, slash commands, subagents, configuração de permissões e um plugin que
faz a ponte dos validators bash existentes. O `CLAUDE.md` original foi mantido;
`AGENTS.md` é a versão das instruções para OpenCode.

## 2. O que foi implementado

| Área | Arquivos | Finalidade |
| --- | --- | --- |
| Instruções | `AGENTS.md`, `.opencode/OPENCODE-PORT.md` | Regras do projeto no formato OpenCode e documentação completa do mapeamento. |
| Configuração | `.opencode/opencode.jsonc` | `instructions`, plugins, watcher e permissões traduzidas de `.claude/settings.json` (bloqueios de `rm -rf`, force push, `.env`, assets binários etc.). |
| Skills | `.opencode/skills/<id>/SKILL.md` (80) | Wrappers que preservam `name`/`description`/`autoinvoke` e instruem o modelo a ler o `SKILL.md` original e seus `references/`. |
| Comandos | `.opencode/commands/<id>.md` (80) | `/prototype`, `/start`, `/skill-test`, … — cada comando carrega a skill correspondente e repassa `$ARGUMENTS`. |
| Agents | `.opencode/agents/<id>.md` (91: 52 jogo + 38 software + `president`, incluindo `web-android-specialist`) | `mode: subagent`, `steps` a partir de `maxTurns`, permissões derivadas de `tools`/`disallowedTools` e nota sobre o tier original. |
| Hooks | `.opencode/plugins/ccgs-bridge/index.js` | Encaminha `validate-commit.sh`, `validate-push.sh`, `validate-write.sh`, `validate-registry.sh`, `validate-assets.sh` e `validate-skill-change.sh` para os hooks de ferramenta do OpenCode, com fail-open. |
| Question fallback | `plugins/question-watchdog/index.ts` | Plugin já existente no upstream, agora ativado pela config do projeto. Também injeta a regra de idioma e localiza o fallback para pt/en/es/fr. |
| Idioma do usuário | `CLAUDE.md`, `AGENTS.md`, 91 agents, 83 skills, gerador e plugin | Detecta o idioma da mensagem e o usa em respostas, perguntas, opções, relatórios e aprovações; código, caminhos, ids e vereditos ficam intactos. |
| Lanes keyless | `plugins/keyless-no-tools/index.ts` | Remove ferramentas de lanes sem suporte, bloqueia delegação, trata HTTP 429 do OVH com retry e fallback para `kilo-free`, e sanitiza schemas de ferramentas incompatíveis com lanes estritas (Beam). |
| Ferramentas | `.opencode/scripts/generate-opencode-layer.py`, `.opencode/scripts/sync-system-layer.py`, `.opencode/scripts/verify-port.py`, `.opencode/scripts/smoke-web-android.py`, `.opencode/scripts/ai-team.py` | Regeneração determinística da camada, sincronização com `/etc/opencode` **e** a config nativa do app, verificação de arquivos + API + ativação de skill com retry curto, smoke web/Android e orquestração inline do AI TEAM em lotes de duas skills. |
| Documentação | `README.md`, `CHANGELOG.md`, este relatório | README apresenta o port para OpenCode V2, linka os detalhes e traz o manual completo do AI TEAM (fluxo, opções, setores, arquivos e veredictos). |

Os 80 `SKILL.md` upstream não foram alterados: o wrapper apenas delega para
eles. Assim, correções no template Claude Code continuam valendo para os dois
runtimes após rodar o gerador.

### Lanes keyless

A instalação usa apenas provedores sem chave, cadastro, cartão ou conta:
`kilo-free` (10 modelos com ferramentas), `ovh` (3, com ferramentas e limite de
requisições), `vlm` (2, sem ferramentas) e `pollinations` (1, sem ferramentas e
prompt curto). `qwen/qwen3.8-27b` foi excluído: exige chave (HTTP 401). Os tiers
`opus`/`sonnet`/`haiku` dos agents originais são herdados do modelo da sessão e
registrados como nota, não como contas separadas. O plugin
`plugins/keyless-no-tools` remove ferramentas das lanes sem suporte, bloqueia
delegação nelas e trata HTTP 429 do OVH com uma retry curta antes de devolver o
trabalho para fallback em `kilo-free`. Também remove palavras de composição no
topo do schema de qualquer ferramenta (`oneOf`/`anyOf`/`allOf`/`enum`/`const`/
`not`); sem isso, lanes estritas como Beam rejeitavam a requisição inteira com
`invalid_function_parameters` por causa do `not` no topo do `oc-ui_show`.

### AI TEAM (todos os rigores)

O skill `/ai-team` funciona em `minimal`, `standard` e `full` — o padrão
permanece `minimal`. Um helper vazio ou um workspace sem `project.yaml` usa os
defaults e o mapa de setores embutido, sem bloquear. Tudo acontece na conversa
principal: não há sessões de setor e nenhuma skill `/team-*` é chamada como
subagent. O presidente carrega no máximo **duas** skills de time por lote,
inline; cada uma delega seus passes de especialista a subagents e devolve
decisões e conflitos ao presidente. O modo `auto` escolhe o setor sempre
necessário, o central padrão e os setores cujas palavras-chave aparecem no brief,
com limite de **três** setores e lotes de dois. Negociações como "sem combate"
são respeitadas; setores ignorados são registrados com motivo. Em todos os
rigores, o presidente pergunta ao usuário entre lotes e repassa a resposta ao
próximo lote, citando setor e decisão. Fora de um lote AI TEAM, as skills
`/team-*` continuam rigorosamente inline. Resultados:
`production/ai-team/results/`; mapa e regras:
`.opencode/config/ai-team-sectors.json`; runner: `.opencode/scripts/ai-team.py`.
Antes do planejamento, `$RUNNER detect` identifica um projeto em andamento e a
skill oferece sugestões de melhorias, refinamento de área conhecida,
documentação do que já existe ou projeto separado. Em seguida, `/ai-team`
pergunta a descrição exata, a orientação (horizontal / vertical / ambos), tipo de
jogo/app, gênero ou domínio, estilo, plataforma e engine/stack; as respostas vão
para `production/ai-team/profile.md`/`.json`, são anexadas ao brief e repetidas
em cada lote. Antes de qualquer lote de equipe, `$RUNNER prototype` cria o
protótipo vN e o presidente exige veredito `PROCEED` após o usuário jogar; `PIVOT`
arranca o protótipo atual sob `prototypes/vN/` (nunca apaga) e reconstrói; `KILL`
encerra com `NOT ASSESSED`. Quando nenhuma palavra-chave de team skill
corresponde, o presidente chama diretamente o subagent adequado em um setor
`sa-*` — nunca inventa uma `/team-*`. O mapa `.opencode/config/ai-team-work-map.json`
organiza a fila por fase: skills Team para pipelines de vários papéis,
subagentes diretos para trabalho delimitado e `PHASE-WARN` quando o dono
pertence a outra fase. Após `/brainstorm` escrever o brief, a skill oferece
`/ai-team` como próxima opção.

## 3. Traduções de runtime

| Construto do Claude Code | Equivalente no OpenCode V2 |
| --- | --- |
| `AskUserQuestion` | `oc-ui_show` (via skill `question-card`, com fallback imediato para texto numerado se o card falhar) |
| `Agent` / `Task` | ferramenta `subagent`, com os IDs de `.opencode/agents/` |
| `Bash` | `shell` |
| `Write` / `Edit` | `write` / `edit` |
| `WebFetch` / `WebSearch` | `webfetch` / `websearch` |
| `TaskCreate` / `TaskUpdate` | `todowrite` quando disponível, senão texto |
| `!`…`` em frontmatter | instrução para executar o comando com `shell` (o OpenCode não expande) |
| `${CLAUDE_SKILL_DIR}` / `${CLAUDE_PROJECT_DIR}` | `.claude/skills/<id>` / raiz do workspace |
| `$ARGUMENTS` | argumentos do slash command |
| `allowed-tools`, `user-invocable`, `model`, `maxTurns` | `permissions`, `metadata.opencode/autoinvoke`, modelo da sessão, `steps` |
| `disable-model-invocation: true` | `opencode/autoinvoke: false` (8 skills continuam acessíveis só por comando) |

## 4. Falhas encontradas e corrigidas

1. **`disable-model-invocation` não era convertido.** O gerador comparava o valor
   com `True` do Python, mas o frontmatter traz a string `true`. Resultado: 8
   skills (`changelog`, `day-one-patch`, `dev-story`, `help`, `hotfix`,
   `launch-checklist`, `settings`, `story-done`) ficavam com
   `autoinvoke: true`. Corrigido pela comparação textual; `verify-port.py`
   agora confirma as 8 flags.
2. **Caminhos de plugin resolvidos a partir da pasta errada.** O OpenCode resolve
   paths relativos em relação a `.opencode/`, não à raiz. `./plugins/...`
   apontava para `.opencode/.opencode/plugins/...` e os plugins falhavam ao
   carregar (`ENOENT` no log). Corrigido para `../plugins/question-watchdog` e
   `./plugins/ccgs-bridge`; ambos aparecem como `active` em `/api/plugin`.
3. **Formato errado na API de comandos.** O verificador esperava `id`, mas
   `/api/command` retorna `name`. Isso causava um `KeyError` e abortava a
   verificação. Corrigido para aceitar `name` ou `id`.

## 5. Verificação

| Verificação | Comando | Resultado |
| --- | --- | --- |
| Port end-to-end | `python3 .opencode/scripts/verify-port.py` | **10/10 PASS** |
| Descoberta via API | incluído no verificador | 83/83 skills, 83/83 commands, 91/91 agents |
| Wrapper prevalece sobre o fallback `.claude/skills` | incluído no verificador | `PASS` para `skill-test` |
| Plugins carregados | `/api/plugin` | `ccgs-bridge`, `question-watchdog` e `keyless-no-tools` `active` |
| Ativação de skill em sessão | `/api/experimental/session/{id}/skill` | HTTP `204`, incluindo aliases ocultos (`changelog`, `story-done`) |
| Linter estático das skills | `bash .claude/scripts/skill-lint.sh all --root .` | 80 skills × 7 checks processados, sem falha dura |
| Suíte Python (original + guardrails) | `python3 -m unittest discover -s tests -p 'test_*.py'` | **181 testes OK**, skips variam por aparelho |
| Sintaxe dos hooks | `find .claude -name '*.sh' -print0 \| xargs -0 -n 1 bash -n` | OK |
| Smoke dos validators | payloads de exemplo para `validate-commit.sh` e `validate-write.sh` | exit `0` |
| Verificação de agents | `bash .claude/scripts/agent-check.sh .` | concluído sem erro |
| Invocação real de `skill-test` | `opencode2 run ...` | Skill carregada; geração final **NOT ASSESSED** — cota do modelo gratuito esgotada |
| Sync repo → `/etc/opencode` | `python3 .opencode/scripts/sync-system-layer.py` | 83 skills, 83 commands, 91 agents sincronizados e regenerados |
| Smoke web/Android | `python3 .opencode/scripts/smoke-web-android.py` | **NOT ASSESSED** — Playwright/Chromium não instalados neste dispositivo |

### Sobre as 17 observações estruturais do linter

O linter sinalizou 17 skills com combinações incomuns, todas esperadas pelo
desenho do framework e nenhuma com falha nos checks automáticos:

- `phases<2` / `no-verdict`: aliases de uma linha (`help`, `settings`, `changelog`,
  `next-step`, `project-stage-detect`, `project-settings`) e os 9 orquestradores
  `team-*`, que executam papéis em fases inline em vez de terem fases próprias
  (ver § 5b).
- `write-without-ask`: `balance-check` e `consistency-check` pedem confirmação
  com `AskUserQuestion` em linguagem diferente do literal `May I write`.

Elas estão registradas aqui para não serem confundidas com regressões do port.

### 5b. Teams no mesmo chat

Os nove skills `team-*` deixaram de encaminhar especialistas para conversas de
subagentes e passaram a ser orquestradores executados na conversa do usuário.
Isso corrige o loop observado no mobile: um team dentro de um subagent não tem
widget de pergunta e só consegue devolver a decisão pendente ao pai, que precisa
reabrir a conversa — o usuário vê a sessão "em execução" sem nenhuma pergunta.

Regras aplicadas (`.claude/docs/in-chat-teams.md`):

- `Agent` / `subagent` removido de `allowed-tools` dos 9 teams; nenhum time ou
  papel é spawnado.
- Cada fase lê `.claude/agents/<id>.md` e é executada inline; fases marcadas como
  paralelas viram passes consecutivos com saídas distintas.
- Toda decisão e toda autorização de escrita usam `AskUserQuestion` no chat
  atual; se o skill rodar dentro de um subagent, ele para e pede para ser
  carregado no chat principal.
- Não há mais "bounded exception" de escrita para subagentes: o orquestrador
  mostra o rascunho/conjunto de arquivos, pergunta "May I write this to [path]?"
  e só escreve após o sim.

`/next-step` recebeu um branch explícito para ações `/team-*`: pergunta "Run
`/team-X` here, in this chat?", carrega o skill no chat atual com `skill` e só
usa crews para ações não-team. O gerador emite essa regra nos 9 wrappers.

Evidências: `tests/test_in_chat_teams.py` (novo), atualizações em
`tests/test_next_step_routing.py`, specs em `studio-tests/skills/team/` e
`studio-tests/skills/utility/next-step.md`; suíte Python 109 testes OK.

### 5c. Branch software no `/brainstorm`

O commit `96d0252` separou o fluxo em dois caminhos. `/brainstorm` pergunta
primeiro se a ideia é um **jogo** ou um **aplicativo/ferramenta**. No ramo
software, ele carrega `.claude/skills/brainstorm/references/software-concept.md`,
escreve `design/software-brief.md`, escolhe um dos 38 papéis `sw-*` listados em
`docs/software-agents.md` e usa skills genéricas de software — sem gates de
diretor de jogo nem `game-concept.md`. Os 38 papéis foram portados como os
demais agents, elevando o total de 51 para 89; `web-android-specialist` depois
elevou para 90. Evidências: 38 specs em
`studio-tests/agents/software/`, `studio-tests/skills/utility/brainstorm.md` e
`docs/software-agents.md`/`.json`; `verify-port.py` conta os agents de forma
dinâmica.

### 5d. Scan externo compartilhado

`@spy` passou a espião de setor (jogos e software). `/brainstorm` roda um scan
obrigatório nos dois ramos e grava `design/external-scan.md` na mesma aprovação
do brief; `/prototype`, `/start`, `/next-step`, `/map-systems` e `/design-system`
leem o arquivo e só pedem um novo scan quando ele está ausente/desatualizado ou
quando uma decisão precisa de evidência nova. Cada proposta de reaplicação passa
pelo "May I write" do documento dono; o agente permanece read-only e sem
ferramenta de pergunta. Protocolo em `.claude/docs/external-scan.md`; guardrails
em `tests/test_spy_agent.py` e nos specs de spy/brainstorm/downstream.

## 6. Lacunas conhecidas

1. Hooks de ciclo de vida do Claude Code (`session-start`, `detect-gaps`,
   `session-stop`, `pre-compact`, auditoria de agent) e `statusLine` não têm
   equivalente neste port.
2. Blocos `!`…`` são instruções para o modelo, não injeção automática de prompt;
   se uma skill assume config pré-carregada, o modelo precisa executar o comando.
3. Tiers `opus`/`sonnet`/`haiku` viram herança do modelo da sessão. Esta
   instalação usa apenas lanes sem chave: `kilo-free` (ferramentas completas),
   `ovh` (ferramentas completas, com limite de requisições), `vlm` e
   `pollinations` (sem ferramentas e com orçamento curto de prompt). Lanes sem
   ferramentas não chamam `subagent`, `question`, `write` ou `edit`: respondem
   diretamente e nunca delegam. OVH pode devolver HTTP 429; tente uma vez e
   faça fallback para outra lane keyless, sem pedir chave ao usuário.
   `memory: project`, `isolation: worktree` e `skills:` pré-carregados dos
   agents continuam sendo notas, não recursos enforcementados pelo runtime.
4. Testes Python que leem config de runtime usam por padrão
   `/root/.oc-opencode2/config/opencode/opencode.jsonc` (config global do app
   mobile), não o `.opencode/opencode.jsonc` deste projeto; agora aceitam
   `OPENCODE_RUNTIME_CONFIG` e `OPENCODE_SYSTEM_DIR` para apontar para outras
   máquinas.
5. Um build completo de jogo (`/prototype`) ainda depende de navegador/dispositivo
   e cota de modelo; `smoke-web-android.py` reporta `NOT ASSESSED` quando
   Playwright/Chromium não estão instalados, em vez de fingir aprovação.
6. Limites e termos das lanes keyless podem mudar sem aviso. Os IDs e modelos
   estão registrados em `/etc/opencode/opencode.json` e devem ser revalidados
   antes de depender de uma lane para trabalho de produção.

## 7. Como validar novamente

```bash
cd /root/projects/Home/Claude-Code-Game-Studios-2

# Regenerar a camada do projeto e espelhar na camada nativa /etc/opencode
python3 .opencode/scripts/generate-opencode-layer.py
python3 .opencode/scripts/sync-system-layer.py

# Verificação principal (arquivos + API + ativação)
OPENCODE_BASE_URL=http://127.0.0.1:4097 \
OPENCODE_SERVER_USERNAME=opencode \
OPENCODE_SERVER_PASSWORD="$(cat /root/.oc-builtin/server.password)" \
python3 .opencode/scripts/verify-port.py

# Smoke web/Android (NOT ASSESSED sem Playwright/Chromium)
python3 .opencode/scripts/smoke-web-android.py

# Checagens upstream
bash .claude/scripts/skill-lint.sh all --root .
bash .claude/scripts/agent-check.sh .
bash .claude/scripts/compat-inventory.sh .

# Suíte Python (usa o venv criado em /tmp/opencode/venv)
OPENCODE_RUNTIME_CONFIG=/root/.oc-opencode2/config/opencode/opencode.jsonc \
OPENCODE_SYSTEM_DIR=/etc/opencode \
/tmp/opencode/venv/bin/python -m unittest discover -s tests -p 'test_*.py'
```

No app, `/skill-test static all` executa o modo estático das 83 skills e
`/prototype` inicia o fluxo de criação de jogo já com os nomes de ferramentas
traduzidos.

## 8. Histórico e publicação

O histórico Git upstream foi preservado a partir de `43e1952`; o remote
`origin` aponta para `https://github.com/Senhorfeudal/Claude-Code-Game-Studios-2.git`.
As mudanças deste port foram adicionadas em commits sobre esse histórico,
mantendo `CLAUDE.md`, `.claude/` e os testes originais intactos. O commit
`1528ac7` converteu os nove teams para execução no chat do usuário, o
`96d0252` uniu os 38 agentes de software (89 no total) e `web-android-specialist`
elevou o total para 90; `1971be3` aplicou o contrato anti-erro aos 90 agents.
A descrição e os topics do GitHub também foram atualizados para destacar o port
(`opencode`, `opencode-v2`), mantendo `claude-code` como compatibilidade.

### Registro de 2026-11-28

- `1971be3` — contrato `## Error-Prevention Rules (non-negotiable)` nos 90 agents.
- `8ccccea` — gerador canônico, specs, sync repo → `/etc/opencode`, rotas
  web/Android, correções de contagem, testes parametrizados, smoke headless,
  plugin keyless com fallback de 429 e revogação documentada do PAT.
- `7ecc0f3` — documentação da autenticação via GitHub CLI e do push bem-sucedido.

O `origin/main` terminou o dia em `7ecc0f3`, com working tree limpo. A sequência
foi fechada como release `v1.5.0` em `fb7f019` (atualização de README, CHANGELOG e
versão do framework).

A camada também foi instalada de forma global em `$OPENCODE_CONFIG_DIR`
(`/root/.oc-opencode2/config/opencode/`): 83 skills completas (com `references/`),
83 commands, 91 agents, plugins, instruções e permissões, todos copiados do
repositório (sem symlink). A verificação em `/tmp/opencode/global-check`
confirmou 82/83 skills, 82/83 commands, 91/91 agents, 3/3 plugins ativos
(`ccgs-bridge`, `question-watchdog`, `keyless-no-tools`) e ativação de
`skill-test` com HTTP 204. Dentro deste repositório, a camada local
`.opencode/` continua tendo precedência sobre a cópia global; a camada nativa
`/etc/opencode/` tem precedência maior fora dele e é atualizada por
`.opencode/scripts/sync-system-layer.py`.

### Credencial exposta e publicação futura

O PAT clássico usado em um push anterior foi colado no chat e revogado por meio
de `POST https://api.github.com/credentials/revoke` (HTTP `202`); uma consulta
seguinte a `/user` com essa credencial retornou `401`. Esse token antigo não
está em arquivo, config do git nem histórico do shell.

Neste dispositivo o GitHub CLI `2.45.0` foi instalado e autenticado por device
flow (`gh auth login --web`). O token OAuth gerado pelo `gh` fica apenas no
arquivo privado do CLI (`/root/.oc-opencode2/config/gh/hosts.yml`), fora do
repositório, e `gh auth setup-git` faz o git usá-lo sem gravar credenciais no
repo. O commit `8ccccea` foi publicado com `git push origin main`.

Para publicações headless, sem `gh`, forneça um token novo apenas no ambiente:

```bash
GITHUB_TOKEN=<token-novo> .opencode/scripts/git-push-with-token.sh main
```

Esse helper usa um credential helper temporário do git e não grava a credencial.
Nunca cole tokens no chat, em issues ou em arquivos do repositório.
