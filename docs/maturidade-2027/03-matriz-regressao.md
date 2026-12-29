# Matriz de regressão

Fluxos que toda entrega deve preservar. Os testes citados foram localizados por nome em `tests/`; a CI os executa em conjunto (2625 aprovados, 1 pulado, em `2fb1b26`). **Estar nesta lista não significa que o fluxo está homologado.**

| Área | Testes (`tests/test_*.py`) | Lacuna conhecida |
|---|---|---|
| Login, sessões, senha, MFA, OAuth | `login_*`, `mfa_*`, `password_change`, `sessao_versao_senha`, `social_auth`, `oauth_mfa_rls_postgres` | MFA do portal não existe |
| Permissões e perfis | `permissions`, `delegacao_permissoes`, `autoridade_sobre_contas`, `modulos_tenant` | Matriz perfil × rota |
| Isolamento multiempresa | `rls_tenant_completo_postgres`, `saas_rls_postgres`, `saas_tenancy`, `audit_hipotese12_isolamento`, `fase8_seguranca_postgres` | #318, #319 |
| Busca e risco | `search*`, `pesquisa*`, `trademark_*`, `registrability*`, `veredito` | Sem benchmark sobre o acervo |
| Relatórios e PDFs | `relatorio_pdf`, `report_integrity`, `consolidated_analysis`, `pesquisas_reemissao_publica` | Regressão visual do PDF |
| Leads e CRM | `leads*`, `lead_*`, `crm*`, `meu_dia`, `automacoes_fluxo` | — |
| Propostas e contratação | `phase4_proposals`, `propostas_*`, `contratacoes`, `phase6_documents` | Aceite ponta a ponta com assinatura externa |
| Jurídico e processos | `juridico*`, `processos`, `carteira_*`, `portfolio*`, `datas` | — |
| Financeiro e pagamentos | `financeiro*`, `conciliacao`, `ofx`, `nfse`, `api_pagamentos`, `pagamentos`, `saas_stripe` | Concorrência de pagamento |
| Portal do cliente | `portal_*`, `uploads_tipos`, `malware_scan` | Cobertura 73% |
| RPI e importadores | `rpi_*`, `badepi_*`, `importar_cnpj_rfb`, `rfb_cnpj` | Volume real |
| Fila e worker | `worker`, `queueing`, `fila_limitador_tenant_auditoria` | #324 |
| E-mail e WhatsApp | `emailing`, `cadencia_*`, `openwa`, `mensageria`, `imap_polling` | Provedores reais não testados |
| Prospecção | `prospeccao*`, `prospect_triagem_constraint` | — |
| Operação | `health`, `observabilidade`, `alertas_*`, `saude_backups`, `deploy_producao`, `tv_monitoramento` | Restauração completa |
| Interface | `tests/frontend/`, `tests/e2e/` (91 E2E, acessibilidade e regressão visual) | Aparelho real |

## Gate mínimo por PR

`ruff`, `pip-audit`, `npm audit`, contrato de ranking, `alembic upgrade head` e `alembic check`, `pytest` com PostgreSQL e Redis reais, frontend, E2E, contrato de RLS e build Docker (todos já na CI).
