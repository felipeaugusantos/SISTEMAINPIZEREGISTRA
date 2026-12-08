# Documentação — Zé Registra

Índice dos documentos técnicos e operacionais. Os nomes dos arquivos foram mantidos
(há links entre eles); aqui eles estão agrupados pelo assunto.

> **Histórico de versões:** o registro oficial de mudanças fica na Central de
> Atualizações (`/admin/atualizacoes`). O `CHANGELOG.md` da raiz cobre só o período
> anterior a 26/08/2026.

## Comece por aqui

| Documento | Para quê |
| --- | --- |
| [README da raiz](../README.md) | Visão geral, funcionalidades, perfis e arquitetura local |
| [matriz-prometido-implementado](matriz-prometido-implementado.md) | O que pode (e o que não pode) ser prometido ao cliente |
| [rc1-checklist](rc1-checklist.md) · [release-candidate](release-candidate.md) · [fase11-release-candidate](fase11-release-candidate.md) | Gates de liberação para produção |
| [api-versioning](api-versioning.md) | Regras de versionamento da API |
| [Manual de uso](materiais/Manual_de_uso_Ze_Registra.docx) · [Apresentação de treinamento](materiais/Apresentacao_treinamento_Ze_Registra.pptx) | Materiais para usuários e treinamento |

## Operação e produção

- [operacao-rc1](operacao-rc1.md) · [fase9-deploy-producao](fase9-deploy-producao.md) — operação e deploy
- Scripts de operação (Windows): [`../scripts/README.md`](../scripts/README.md)
- [operacao-recuperacao-desastre](operacao-recuperacao-desastre.md) · [rpo-rto](rpo-rto.md) — backup, restauração e metas
- [slo-e-criterios-incidente](slo-e-criterios-incidente.md) · [fase7-observabilidade-rollback](fase7-observabilidade-rollback.md) · [fase11-observabilidade-seguranca](fase11-observabilidade-seguranca.md)
- [incidente-perda-dados-2026-09-05](incidente-perda-dados-2026-09-05.md) — post-mortem
- [tv-monitoramento](tv-monitoramento.md) · [monitoramento-erros-uso-2026-11-16](monitoramento-erros-uso-2026-11-16.md)
- [dois-provedores-email](dois-provedores-email.md) · [recuperacao-senha-sem-email](recuperacao-senha-sem-email.md)
- WhatsApp: [whatsapp-openwa-runbook](whatsapp-openwa-runbook.md) · [whatsapp-calendario-aquecimento](whatsapp-calendario-aquecimento.md)

## Segurança

- [pentest-seguranca-2026-09-30](pentest-seguranca-2026-09-30.md) · [seguranca-semana1-runbook](seguranca-semana1-runbook.md)
- [fase3-seguranca-saas](fase3-seguranca-saas.md) · [fase8-testes-seguranca](fase8-testes-seguranca.md)
- Privacidade e retenção: [fase4-governanca-retencao](fase4-governanca-retencao.md) · [fase5-politica-privacidade-versionada](fase5-politica-privacidade-versionada.md) · [fase6-identidade-visual-lgpd](fase6-identidade-visual-lgpd.md)
- [fase4-feature-flags](fase4-feature-flags.md) · [fase5-liberacao-gradual](fase5-liberacao-gradual.md) — liberação controlada

## Pesquisa, busca e RPI

- [busca-benchmark-fase4](busca-benchmark-fase4.md) · [fase8-busca-avancada](fase8-busca-avancada.md) · [fase7-busca-inteligencia-visual](fase7-busca-inteligencia-visual.md) · [fase8-busca-inteligencia-visual](fase8-busca-inteligencia-visual.md)
- [fase2-operacao-rpi](fase2-operacao-rpi.md) · [fase5-rpi-processos](fase5-rpi-processos.md) · [fase3-multimarcas-classes](fase3-multimarcas-classes.md)
- [fase9-monitoramento-preventivo](fase9-monitoramento-preventivo.md) · [fase9-colidencias-monitoramento](fase9-colidencias-monitoramento.md)
- Benchmarks e dados de referência: [`benchmark/`](benchmark/)

## Comercial, CRM e portal

- [fase3-crm-automacao](fase3-crm-automacao.md) · [fase4-crm-automacao](fase4-crm-automacao.md) · [fase6-automacoes-fluxo](fase6-automacoes-fluxo.md) · [crm-lead-dialog-17-2](crm-lead-dialog-17-2.md)
- Propostas: [fase4-propostas-aceite-protocolo](fase4-propostas-aceite-protocolo.md) · [fase5-propostas-aceite-protocolo](fase5-propostas-aceite-protocolo.md)
- Documentos e assinatura: [fase6-assinatura-documentos](fase6-assinatura-documentos.md) · [fase7-assinatura-documentos](fase7-assinatura-documentos.md) · [fase7-documentos-assinatura](fase7-documentos-assinatura.md)
- [fase6-portal-cliente](fase6-portal-cliente.md) · [fase6-reporte-problemas](fase6-reporte-problemas.md)

> Alguns temas aparecem em dois ou três arquivos (propostas, assinatura e busca visual),
> porque cada fase gerou o seu. Ao consultar, comece pelo número de fase mais alto e use
> os anteriores como histórico.

## Jurídico e financeiro

- Operação jurídica: [fases 0 e 3](operacao-juridica-fases-0-e-3.md) · [fases 0–4 (auditoria)](auditoria-operacao-juridica-fases-0-4-2026-09-25.md) · [fases 5 e 6](operacao-juridica-fases-5-6-2026-09-25.md) · [fase 7](operacao-juridica-fase-7-2026-09-25.md) · [fase4-passagem-financeiro-juridico](fase4-passagem-financeiro-juridico.md)
- Financeiro: [auditoria-financeiro-fases0-3](auditoria-financeiro-fases0-3.md) · [financeiro-fases4-5](financeiro-fases4-5.md) · [fase10-financeiro](fase10-financeiro.md) · [fase10-financeiro-portal-servicos](fase10-financeiro-portal-servicos.md)
- Indicadores e relatórios: [fase5-indicadores](fase5-indicadores.md) · [fase0-2-central-relatorios](fase0-2-central-relatorios.md)

## Auditorias e diagnósticos

[diagnostico-evolucao-2026-08-17](diagnostico-evolucao-2026-08-17.md) ·
[relatorio-2026-09-08](relatorio-2026-09-08.md) ·
[auditoria-crm-leads-2026-09-10](auditoria-crm-leads-2026-09-10.md) ·
[plano-melhoria-auditoria-filas-2026-10-08](plano-melhoria-auditoria-filas-2026-10-08.md) ·
[auditoria-centro-operacoes-2026-10-27](auditoria-centro-operacoes-2026-10-27.md) ·
[auditoria-complementar-2026-10-28](auditoria-complementar-2026-10-28.md) ·
[auditoria-centro-operacoes-2026-11-16](auditoria-centro-operacoes-2026-11-16.md) ·
[centro-operacoes-etapa1-2026-11-16](centro-operacoes-etapa1-2026-11-16.md) ·
[auditoria-funcional-interface](auditoria-funcional-interface.md) ·
[auditoria-fase1](auditoria-fase1.md)

## Histórico por fase (projeto de evolução)

[Fase 0 — baseline](fase0-baseline-controle-desenvolvimento.md) ·
[Fase 0 — diagnóstico](fase0-diagnostico-preparacao.md) ·
[Fase 1](fase1-cadastro-tecnico-versoes.md) ·
[Fase 2 — atualizações](fase2-central-atualizacoes.md) ·
[Fase 12](fase12-testes-obrigatorios.md) ·
[Fase 13](fase13-documentacao-entrega.md) ·
[Fase 10 — encerramento](fase10-encerramento-licoes-aprendidas.md) ·
[Fase 11 — retrospectiva](fase11-retrospectiva-geral.md)

## Material visual

Capturas e referências de identidade visual, sem texto normativo:
[`brand-loading/`](brand-loading/) · [`login-logo/`](login-logo/) ·
[`operations-brand/`](operations-brand/) · [`sidebar-header/`](sidebar-header/) ·
[`tv-monitoramento-mobile/`](tv-monitoramento-mobile/)
