# Status da missão de maturidade 2027

Atualizado em 31/12/2026. Status: BACKLOG, EM ANÁLISE, EM DESENVOLVIMENTO, EM TESTES, AGUARDANDO APROVAÇÃO, APROVADO, BLOQUEADO, CONCLUÍDO.

Responsável: @felipeaugusantos (aprovação).

| Fase | Issue | Prio. | Status | PR | CI | Bloqueio / pendência |
|---|---|---|---|---|---|---|
| 0 Diagnóstico | — | P0 | AGUARDANDO APROVAÇÃO | este PR | ver PR | Aprovação |
| 1 | #314 | P0 | BACKLOG | #313 (mitigação já na `main`) | aprovada | Correção do Pillow |
| 1 | #315 | P0 | BACKLOG | — | — | Autorização administrativa |
| 1 | #316 | P0 | BACKLOG | — | — | Ferramenta e decisão de visibilidade |
| 1 | #317 | P1 | BACKLOG | #307–#310 | — | — |
| 2 | #318 | P0 | CONCLUÍDO | #332 | aprovada na `main` | Produção não verificada |
| 2 | #319 | P0 | EM ANÁLISE | #340 | aprovada na `main` | Matriz integrada; 10 chamadas inconclusivas; MFA fica na #320 |
| 2 | #319 (correções) | P0 | CONCLUÍDO | #336, #339 | aprovada | Deploy não feito; produção não verificada |
| 2 | #320 | P0 | AGUARDANDO APROVAÇÃO | #343 | ver PR | Revisão; portal adiado; falta redefinição de MFA por administrador |
| 3 | #321 | P0 | BACKLOG | — | — | Especialista |
| 4 | #322 | P1 | BACKLOG | — | — | Custo |
| 4 | #323 | P1 | BACKLOG | — | — | Ambiente descartável |
| 5 | #324 | P1 | BACKLOG | — | — | — |
| 5 | #325 | P1 | BACKLOG | — | — | Depois do #324 |
| 6 | #326 | P1 | BACKLOG | — | — | Homologação |
| 7 | #327 | P1 | BACKLOG | — | — | Decisão |
| 8 | #328 | P1 | BACKLOG | — | — | Planos |
| 9–10 | #329 | P1 | BACKLOG | — | — | Fases anteriores |

## Evidências

- `main` em `2fb1b26`: run 52633937486 aprovado.
- Cobertura 75,62% em `4f5284d` (run 50721385032).
- #318: run 52742059626 aprovado; todas as tabelas com `organizacao_id` do banco da CI têm RLS forçado (exceção documentada: `feature_flags_eventos`). Produção não verificada.

- #319: sobre a `main` em `09778da`, suíte local com PostgreSQL e Redis: 2711 passed, 2 skipped; matriz 12 passed.
- #336 e #339 integrados à `main` com CI aprovada. Não implantados nem homologados em produção.

- #332 e #340 integrados à `main` (`7d4b7e2`); run 52963229545 aprovado. Sem deploy.

## Decisões tomadas

- 29/12/2026: iniciar exclusivamente pela Fase 0 (responsável).
- 30/12/2026: diagnóstico aprovado; começar pela #318, em PR próprio, sem merge (responsável).

- 30/12/2026: corrigir as falhas da #319 em PRs próprios e integrar o #336 e o #339 (responsável).

- 31/12/2026: integrar o #332 e o #340, sem deploy (responsável).

- 31/12/2026: exigir MFA de toda conta do painel; portal fica para depois (responsável).

## Decisões pendentes

1. Destino do PR #311 (o #312 foi mergeado em 30/12).
2. Visibilidade e licença do repositório.
3. Quem revisa o benchmark.
4. MFA no portal do cliente.
5. Orçamento para WAL/PITR e armazenamento imutável.
