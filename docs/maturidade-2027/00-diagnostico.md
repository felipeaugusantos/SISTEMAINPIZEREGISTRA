# Fase 0 — Diagnóstico técnico

Data: **29/12/2026** · Commit auditado: `4f5284d`, reconferido em `2fb1b26` (merge do PR #313, feito durante a auditoria).

## Método e limites

- Feito: leitura de código, configuração e documentos; consultas à API do GitHub (somente leitura, além da criação das Issues); logs da CI; leitura remota dos repositórios do Radar.
- **Não feito:** acesso a produção ou à VPS; execução local de testes, `pip-audit`, `npm audit`, build Docker ou carga (os resultados citados são da CI); varredura de segredos com ferramenta dedicada (só busca por padrões); revisão jurídica do benchmark; revisão linha a linha do código.

Classificação: **Confirmado**, **Parcial**, **Já corrigido**, **Não aplicável**, **Pendente** (de evidência).

## Resumo

1. A base é mais madura do que o enunciado supõe: RLS com contexto por transação, MFA, CSRF, sessões revogáveis, rate limiting, fila com dead-letter e idempotência, backup cifrado e simulado semanal já existem.
2. Os maiores riscos abertos são de **governança** (`main` sem proteção, repositório público, secret scanning desativado), **recuperação** (RPO de até 24h, RTO nunca medido ponta a ponta) e **homologação da busca** (nenhum dataset revisado por especialista).
3. A verificação de RLS na CI cobre uma lista fixa de tabelas; a verificação completa existe (`docker/verificar-rls.sh`), mas só roda manualmente.

## Repositório

| Item | Estado | Evidência |
|---|---|---|
| Branch principal | `main` em `2fb1b26` | `git fetch` em 29/12 |
| CI da `main` | Aprovada: 2625 testes, 1 pulado; 91 E2E | run 52633937486 |
| PRs abertos | #311, #312 (CI vermelha pelo `pip-audit` anterior ao #313); #312 está em conflito com a `main`; #307–#310 Dependabot | `gh pr list` |
| Issues anteriores | Nenhuma | `gh issue list --state all` |
| Proteção da `main` / rulesets | Não existem | API retorna 404 e `[]` |
| Releases | Nenhuma; tags `baseline-fase0` e `v1.0.0-rc1` | `gh release list`, `git tag` |
| Visibilidade / licença | **Público**, sem licença, 1 fork, 2 colaboradores (1 admin) | API do repositório |
| Secret scanning / push protection / security updates | Desativados | `security_and_analysis` |
| Code scanning | Sem análise | API |
| CODEOWNERS / SECURITY.md | Ausentes | árvore da `main` |
| Dependabot | pip, actions, docker; **falta npm** | `.github/dependabot.yml` |
| CHANGELOG | Desatualizado desde 26/08/2026 (declarado no arquivo) | `CHANGELOG.md` |

### Impacto de tornar o repositório privado

- O fork existente continua público com o conteúdo já copiado; o que foi publicado deve ser tratado como exposto.
- Proteção de branch em repositório privado exige plano pago no GitHub.
- GitHub Actions passa a consumir cota de minutos (a CI leva cerca de 6 minutos por execução).
- Há relatórios de segurança e de incidente versionados em `docs/`, hoje públicos.

Nada foi alterado.

## Dependências e segredos

| Apontamento | Classificação | Evidência |
|---|---|---|
| pypdf 6.21.4 (CVE-2026-150312, GHSA-vxwm-8m4v-3m2w) | **Já corrigido** | Dependência direta. `uv.lock` em 7.4.2 (PR #313); corrigido desde 7.2.0; 7.4.2 é a última no PyPI. Uso no app: `app/cli/sincronizar_alto_renome.py` |
| Pillow 13.0.0 (CVE-2026-137940, GHSA-rr9w-vmjp-9cg9) | **Confirmado, mitigado** | Dependência direta. Sem versão corrigida (aviso cobre `<= 13.0.0`; 13.0.0 é a última no PyPI). Falha em `ImageMath`, que não é importado em `app/`, `scripts/` nem `tests/`. CI usa `--ignore-vuln` comentado. **Risco residual:** reintrodução do uso sem que a CI avise (#314) |
| npm (produção) | Sem achados | `npm audit`: 0 vulnerabilidades na CI |
| Segredos no histórico | **Pendente** | Busca por padrões de chave (AWS, Stripe, Anthropic, GitHub, Google, Slack, chave privada) em `git log --all -p`: nada encontrado; nenhum `.env`, chave ou dump adicionado (só `.env.example` e um certificado de CA). Não substitui gitleaks (#316) |
| Senha do `inpi_app` exposta durante o pentest de 30/09 | **Pendente** | A troca é uma ação manual em `docs/pentest-seguranca-2026-09-30.md`; não há evidência no repositório de que foi feita |

## Aplicação

FastAPI + PostgreSQL (pgvector) + Redis, com serviços `api`, `worker`, `rpi-sync`, `migrate`, ClamAV e Ollama opcional. Não há camadas `services/` nem `repositories/`: a regra de negócio vive em boa parte nos módulos de rota.

### Tamanho e complexidade

Medido com script `ast` (aproximação da complexidade ciclomática): 1872 funções, **89 com complexidade > 15**, **77 com mais de 100 linhas**, sem ciclos de import no nível de módulo (imports locais não contam), 112 capturas de `Exception` amplas (22 em `emailing.py`, 10 em `worker.py`). Há imports de rota para rota (`app.api.*` entre si).

| Arquivo | Linhas | Rotas |
|---|---|---|
| `app/api/leads.py` | 4131 | 46 |
| `app/api/juridico.py` | 3334 | 33 |
| `app/api/portal_cliente.py` | 2666 | 38 |
| `app/api/carteira.py` | 2095 | 21 |
| `app/web/static/lead-dialog.js` | 2033 | — |
| `app/api/prospeccao.py` | 1913 | 18 |
| `app/api/leads_propostas.py` | 1873 | 17 |
| `app/models/_core.py` | 1378 | — |
| `app/worker.py` | 1080 | — |

Funções mais complexas: `worker.processar` (724 linhas, ~112), `relatorios.gerar_pdf_relatorio` (438, ~72), `pesquisas.gerar_resumo_pesquisa` (352, ~64), `leads.atualizar_status_lead` (~52), `juridico._executar_motor_organizacao_core` (~51).

Duplicação de componentes frontend: **Pendente** (não analisada).

### Cobertura (CI, linhas + branches)

| Alvo | Enunciado | Medido | Classificação |
|---|---|---|---|
| Global | 75,62% | 75,62% em `4f5284d`; piso na CI: 65% | Confirmado |
| Worker | 40% | 40% | Confirmado |
| Aprendizado de máquina | 48% | `trademarks/learning.py` 48% (`api/aprendizado.py` 49%) | Confirmado |
| Portal do cliente | 73% | 73% | Confirmado |
| Jurídico | 75% | 75% | Confirmado |

Financeiro tem pontos baixos: `financeiro/consultas.py` 30%, `cadastros.py` 58%, `lancamentos.py` 59%.

## Segurança multiempresa

| Controle | Classificação | Evidência / lacuna |
|---|---|---|
| RLS e FORCE | Parcial | Migrações e testes com PostgreSQL real; CI confere 11 tabelas e testes fixam mais 14. Cobertura total só no script manual (#318) |
| Contexto de organização na transação | Implementado | `app/database.py` reaplica em `after_begin`; `set_config(..., true)` |
| Usuário sem privilégios | Implementado no repositório | `inpi_app`; CI verifica `rolbypassrls`. Produção: pendente |
| MFA de operadores | Parcial | Obrigatório para superadmin, administrador, ceo, tech, supervisor, financeiro e comercial. `auditor` lê financeiro e usuários sem obrigação (#320) |
| MFA do portal do cliente | Não implementado | Sem referência em `portal_cliente.py` |
| CSRF (operadores e portal) | Implementado | `exigir_csrf`, `exigir_csrf_portal` |
| Sessões revogáveis, rate limiting | Implementado | `revogada_em`; `RateLimiter` em login, recuperação, upload, mensagem |
| Uploads | Implementado | Validação de tipo e ClamAV (ligado em `compose.production.yaml`) |
| Webhooks | Implementado | Assinatura no Stripe (idempotente por `event_id`) e Clicksign |
| Isolamento por domínio funcional | Parcial | Testes existem, sem matriz única domínio × perfil (#319) |
| Exportações, links públicos, logs, tokens de integração | Pendente | Não auditados nesta fase |

## Motor de busca

| Apontamento | Classificação | Evidência |
|---|---|---|
| Baseline com 3 casos, pendente de revisão | Confirmado | `search-benchmark-baseline.candidate.v1.json` |
| Falta de dataset maior | **Parcial** | Já existe `search-benchmark-candidato-inpi.v1.json` com **200 casos** gerados de despachos de indeferimento do INPI, **pendentes de revisão jurídica**. O volume dos estágios 1 e 2 existe como candidato; o que falta é a revisão |
| Métricas | Parcial | Recall/Precision@5/10/20, MRR, p50/p95/p99 e falsos negativos críticos implementados. CPU e memória não |
| Gate de regressão | Parcial | A CLI (`avaliar_busca_marcas.py`) cobre recall, precision, MRR e p95; o gate da API figurativa só recall e MRR. A CI roda testes do contrato, não o benchmark sobre o acervo |
| Recall@20 ≥ 70%, p95 ≤ 15s | Pendente | Sem baseline aprovada |
| Separação de scores e não garantia de registro | Implementado | `docs/busca-benchmark-fase4.md`, matriz prometido × implementado |

## Confiabilidade e recuperação

| Apontamento | Classificação | Evidência |
|---|---|---|
| Backup diário validado | Implementado | `backup-banco.sh`; retenção local de 7 dias |
| Cópia externa cifrada (banco e uploads) | Implementado no código | AES-256-CBC, 30 dias; só roda se existir `.backup-offsite.env`. **Configuração em produção: pendente.** CBC não autentica o conteúdo; o banco é conferido só pelo cabeçalho |
| Armazenamento imutável | Não implementado | O próprio script apaga cópias remotas antigas |
| WAL / PITR | Não implementado | Sem configuração de archiving |
| RPO ≤ 1h | **Não atendido** | `docs/rpo-rto.md` declara ≤ 24h |
| RTO ≤ 2h | **Pendente** | O documento diz que é estimativa não validada |
| Simulado de restauração | Implementado | Semanal; compara 5 tabelas; não restaura uploads nem sobe a aplicação |
| Consistência banco × documentos | Parcial | Dump e tarball são gerados em momentos diferentes |
| Incidente de 05/09/2026 | Causa não identificada | Sem `pgAudit`/`log_statement` |

## Infraestrutura

- Capacidade das VPS (4 vCPU/6 GB e 4 vCPU/16 GB): informada no enunciado, **pendente** de confirmação.
- A VPS de aplicações hospeda também EZRA ERP e Radar HML (descrição do PR #311). Demais serviços: pendente.
- `work_mem=64MB` e paralelismo desligado (`compose.yaml`); o valor vale por operação e por conexão, então precisa ser medido sob concorrência.
- Nenhum limite de memória ou CPU por serviço nos dois arquivos Compose.
- Pool do SQLAlchemy no padrão (`pool_pre_ping` apenas).

## Integração com o Radar

Repositórios `zetech-software/zetech-radar` e `zetech-radar-ui`, privados. O Radar usa FastAPI + MySQL e tem importação de CNPJ, score, oportunidades, registro de supressão, MFA e retenção próprios.

- Sobreposição confirmada em nível de funcionalidade: importação de CNPJ, prospecção, score e supressão de contatos. Equivalência de comportamento: **pendente**.
- Nenhuma referência ao Radar em `app/` deste repositório além do monitoramento proposto no PR #311: não há integração hoje.
- A autenticação atual do INPI para integrações (`X-Integration-Key` / Bearer, `CredencialIntegracao`) é candidata a base do contrato (#327).

## Preparação comercial

Planos, trial, assinatura Stripe (desligada por padrão) e webhook existem. Suspensão, reativação, cancelamento, exportação e retenção: **pendente** de verificação funcional. A matriz prometido × implementado foi revisada pela última vez em 12/09/2026 (#328).
