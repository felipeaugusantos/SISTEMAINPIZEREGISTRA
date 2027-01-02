# Matriz de riscos

Probabilidade (P) e impacto (I): Alta, Média, Baixa. São avaliação técnica, não medição.

| # | Risco | P | I | Mitigação | Issue |
|---|---|---|---|---|---|
| R1 | Alteração ou exclusão da `main` sem revisão | M | A | Proteção de branch e PR obrigatório | #315 |
| R2 | Segredo no histórico de repositório público | B | A | gitleaks, secret scanning, rotação | #316 |
| R3 | Tabela nova sem RLS passa pela CI | M | A | Verificação dinâmica bloqueante | #318 |
| R4 | Acesso cruzado em fluxo não coberto (exportação, fila, link público) | B | A | Matriz de isolamento | #319 |
| R5 | Conta sem MFA obrigatório lê dados sensíveis | M | M | Revisar política | #320 |
| R6 | Perda de até 24h de dados (já houve incidente sem causa identificada) | M | A | Estudo WAL/PITR, auditoria de banco | #322 |
| R7 | Recuperação falha ou demora mais que 2h | M | A | Simulação completa | #323 |
| R8 | Cópia externa não configurada ou apagável por quem compromete o servidor | M | A | Confirmar em produção; imutabilidade | #322 |
| R9 | Busca perde anterioridade relevante sem detecção | M | A | Dataset revisado e gate | #321 |
| R10 | Regressão no worker (40% de cobertura, função de 724 linhas) | M | M | Testes antes de refatorar | #324, #325 |
| R11 | Falta de memória na VPS compartilhada | M | A | Medir, limitar, carga em homologação | #326 |
| R12 | Exceção do Pillow permanece após a correção ou `ImageMath` passa a ser usado | B | M | Teste-guarda e revisão | #314 |
| R13 | PRs concorrentes alterando `uv.lock` e `ci.yml` | A | B | Um PR por assunto; rebase antes de merge | #317 |
| R14 | Duas bases de prospecção e supressão divergentes (contato indevido, LGPD) | M | A | Contrato com supressão sincronizada | #327 |
| R15 | Promessa comercial acima do implementado | M | M | Matriz atualizada | #328 |

## Riscos deste próprio diagnóstico

- O repositório é público: estes documentos descrevem lacunas (sem passos de exploração). Se preferir, o PR pode ser fechado e os arquivos mantidos fora do repositório.
- Itens marcados como pendentes podem esconder riscos não listados.
