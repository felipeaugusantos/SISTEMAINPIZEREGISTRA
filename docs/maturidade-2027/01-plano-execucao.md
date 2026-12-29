# Plano de execução

Cada item vira um ou mais PRs independentes. Nenhuma fase começa sem autorização. Merge, deploy, mudanças administrativas no GitHub e infraestrutura exigem autorização específica.

## Ordem proposta

| Ordem | Issue | Fase | Prio. | Entrega | Depende de decisão |
|---|---|---|---|---|---|
| 1 | #315 | 1 | P0 | Proteção da `main`, CODEOWNERS, SECURITY.md, releases | Sim (admin) |
| 2 | #316 | 1 | P0 | Varredura de segredos, visibilidade, licença | Sim (instalar gitleaks; visibilidade) |
| 3 | #318 | 2 | P0 | Verificação completa de RLS na CI | Não |
| 4 | #314 | 1 | P0 | Teste-guarda do `ImageMath` e revisão da exceção | Não |
| 5 | #319 | 2 | P0 | Matriz de isolamento com duas organizações | Não |
| 6 | #320 | 2 | P0 | Política de MFA | Sim (quais perfis; portal) |
| 7 | #321 | 3 | P0 | Revisão do benchmark | Sim (quem é o especialista) |
| 8 | #323 | 4 | P1 | Simulação completa de recuperação | Ambiente descartável |
| 9 | #322 | 4 | P1 | Estudo WAL/PITR e cópia imutável | Sim (custo) |
| 10 | #317 | 1 | P1 | Dependabot npm e PRs pendentes | Parcial |
| 11 | #324 | 5 | P1 | Testes de worker e filas | Não |
| 12 | #325 | 5 | P1 | Refatoração incremental (depois do #324) | Não |
| 13 | #326 | 6 | P1 | Capacidade em homologação | Sim (ambiente) |
| 14 | #327 | 7 | P1 | Contrato de integração com o Radar | Sim (divisão de responsabilidades) |
| 15 | #328 | 8 | P1 | Matriz comercial e onboarding | Sim (planos) |
| 16 | #329 | 9–10 | P1 | Homologação e Release Candidate | Depois das anteriores |

Antes do item 1: decidir o destino dos PRs abertos #311 e #312 (o #312 está em conflito com a `main`).

## Critérios de aceite por fase

| Fase | Critérios |
|---|---|
| 0 | Diagnóstico, plano, riscos, regressão e status em PR; Issues criadas; aprovação do responsável |
| 1 | Vulnerabilidades corrigidas ou formalmente mitigadas; CI aprovada; nenhum segredo novo; governança documentada; funcionalidades preservadas |
| 2 | Nenhum acesso cruzado nos cenários executados; MFA conforme política; permissões no backend; testes com PostgreSQL real; CI aprovada |
| 3 | Benchmark reproduzível; dataset versionado; métricas documentadas; regressão automatizada; revisão humana antes da homologação jurídica; sem impacto em produção |
| 4 | RPO e RTO medidos, não estimados; cópia externa validada; banco e documentos restaurados juntos em ambiente descartável |
| 5 | Cobertura global ≥ 80% e depois ≥ 85%; worker ≥ 80%; testes de comportamento, concorrência e idempotência; contratos preservados |
| 6 | Limites de parada definidos antes; capacidade, gargalos e custos apresentados; nada contratado automaticamente |
| 7 | Contrato de API versionado; sem tabelas compartilhadas; prospecção atual preservada |
| 8 | Matriz reclassificada nas seis categorias; onboarding por segmento; sem cobrança real |
| 9–10 | Jornadas por perfil executadas com dados fictícios; parecer Aprovado / com ressalvas / Reprovado; sem deploy automático |

## Padrão de Pull Request

Os 16 itens do enunciado (objetivo até próxima atividade), um assunto por PR.
