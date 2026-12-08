# Matriz “prometido × implementado”

Revisão técnica em **15/08/2026** (linhas de alertas, cobrança, patentes e protocolo revisadas em **08/12/2026**), com uma correção pontual em **12/09/2026** (ver linha "Painel do próprio cliente" — o módulo relevante foi implementado dois dias depois da revisão original e a matriz não tinha sido atualizada desde então). Esta matriz transforma promessas comerciais em critérios verificáveis e deve ser atualizada antes de cada demonstração, proposta ou liberação para cliente.

## Como interpretar

- **IMPLEMENTADO:** existe fluxo utilizável, persistência e cobertura de testes no sistema atual.
- **PARCIAL:** existe uma parte funcional, mas há dependência operacional ou escopo incompleto.
- **NÃO_IMPLEMENTADO:** não deve ser anunciado como funcionalidade disponível.
- **DEPRECATED:** compatibilidade mantida temporariamente, sem uso recomendado em novos fluxos.

Dependências de equipe, contrato ou integração externa são descritas como condição operacional na última coluna; não constituem uma classificação separada.

> As situações nas tabelas abaixo seguem os mesmos significados das categorias acima,
> mesmo quando uma linha legada aparece com capitalização diferente.

## Pesquisa, análise e relatório

| Promessa ao cliente | Situação | Evidência atual | Lacuna / condição de aceite |
| --- | --- | --- | --- |
| Pesquisa indicativa de marcas no INPI | Implementado | Importação e consulta da Seção V das RPIs, busca exata e ampliada | Manter sincronização, qualidade e monitoramento da cobertura das RPIs |
| Resultado inicial automatizado | Implementado | Resumo público, motor determinístico, matriz INPI e estimativa indicativa | Deve continuar identificado como estimativa, nunca garantia de registro |
| Relatório técnico completo | Parcial | PDF interno versionado e liberado pela equipe em Leads | A qualidade final depende da revisão e do parecer humano |
| Análise de registrabilidade | Parcial | Regras auditáveis, alto renome, afinidade, classes e agente de registrabilidade | Critérios “não analisados” exigem dados complementares ou revisão especializada |
| Probabilidade baseada em histórico | Parcial | Pipeline supervisionado, validação temporal, faixa de incerteza e gate de produção | Só exibir previsão quando existir modelo aprovado pelos critérios automáticos |
| Garantia de concessão da marca | Não implementado | O sistema não faz nem deve fazer essa promessa | O exame e a decisão pertencem ao INPI |

## Atendimento e operação

| Promessa ao cliente | Situação | Evidência atual | Lacuna / condição de aceite |
| --- | --- | --- | --- |
| Acompanhamento comercial estruturado | Implementado | Leads agrupados por contato, pipeline, responsável, próxima ação, tags e CRM | Definir SLA e disciplina operacional da equipe |
| Histórico de contatos | Implementado | Ligações, reuniões, WhatsApp, e-mail e observações em linha do tempo auditável | A interação precisa ser registrada pelo operador |
| Acompanhamento de processos no INPI | Implementado | Carteira, cadastro manual, busca por procurador, vinculação e movimentações da RPI | Não equivale a monitoramento oficial de prazo jurídico |
| Alertas por e-mail e WhatsApp | Parcial (revisado 08/12/2026) | Vigilância preventiva (`app/vigilancia.py`) enfileira aviso por WhatsApp somente com consentimento registrado; alertas ativos (`app/alertas_ativos.py`) rodam no worker, desligados por padrão (`ALERTAS_ATIVOS_ENABLED`); cadências por e-mail e WhatsApp (`app/cadencia_*.py`) | Depende de provedor SMTP/OpenWA configurado e de ativação por feature flag; alertas de prazo de processo continuam sujeitos a confirmação humana |
| Atendimento humano especializado | PARCIAL | Parecer humano, responsáveis e histórico são suportados pelo sistema | Depende de equipe qualificada, escala e SLA contratados |
| Protocolo de pedido em 24 horas | Parcial (revisado 08/12/2026) | SLA de 24 horas úteis controlado por proposta (aceite, pagamento e documentação completa), com responsável, comprovante e motivo de atraso auditável (`app/api/leads_propostas.py`) | O depósito no INPI continua manual: não há integração automatizada de protocolo; o prazo só vale após aceite, pagamento e documentos |

## Plataforma e gestão

| Promessa ao cliente | Situação | Evidência atual | Lacuna / condição de aceite |
| --- | --- | --- | --- |
| Centro de Operações multiempresa | Implementado | Organizações, usuários, perfis, permissões, sessões, limites e RLS | Executar teste recorrente de isolamento entre organizações |
| Gestão financeira | Implementado | Contas a pagar/receber, parcelas, formas, baixas, estornos, cancelamentos e log | Não substitui contabilidade fiscal nem conciliação bancária |
| Segurança administrativa | Implementado | Senhas Argon2, MFA TOTP, CSRF, sessões, trilha de auditoria e rate limit | MFA deve ser obrigatório para perfis privilegiados antes da produção ampla |
| Login Google e Apple | Parcial | Fluxos OAuth e vinculação de identidade estão implementados | Depende das credenciais, branding e aprovação dos provedores |
| Recuperação de senha por e-mail | PARCIAL | Tokens seguros e Mailpit no ambiente local | Produção requer provedor SMTP, domínio e políticas SPF/DKIM/DMARC |
| Painel do próprio cliente | Implementado (12/09/2026) | Login e sessão próprios do cliente (`app/api/portal_cliente.py`, separado da autenticação de operadores), tela dedicada (`app/web/portal-cliente.html`); assinatura eletrônica de propostas e documentos, acompanhamento de processos e prazos, mensagens com o escritório, upload/download de arquivos, notificações e timeline de eventos; coberto por `tests/test_portal_cliente.py` e `tests/test_portal_cliente_upload_scan.py` | Recuperação de acesso depende do provedor SMTP em produção (mesma condição já registrada para "Recuperação de senha por e-mail") |
| Cobrança automática de assinatura | Parcial (revisado 08/12/2026) | Planos, trial, limites e suspensão; checkout Stripe e eventos de assinatura (`app/api/saas.py`, `EventoAssinaturaStripe`); webhook de pagamento unificado (`app/api/pagamentos.py`) | Desligado até haver credenciais e preços de produção (`STRIPE_SAAS_ENABLED`); conciliação bancária completa ainda não é garantida |
| Monitoramento de marketplaces e domínios | Não implementado | O escopo atual é INPI/RPI | Exige novas fontes, termos de uso, conectores e regras próprias |
| Gestão de patentes e contratos | Parcial (revisado 08/12/2026) | Módulo Portfólio de PI (`app/api/portfolio_pi.py`) com ativos do tipo marca, patente, modelo de utilidade, desenho industrial, contrato, cessão, licença e franquia, documentos e vínculo com processos | Cadastro e gestão manual: não há ingestão automática de patentes/desenhos nem motor de prazos para eles (o motor jurídico é só da Seção V) |

## Regras para materiais comerciais

1. Usar “pesquisa indicativa”, “chance estimada” e “apoio à decisão”.
2. Não usar “marca aprovada”, “registro garantido” ou “análise jurídica automática”.
3. Explicar quando uma função depende de revisão humana ou de configuração externa.
4. Vincular novas promessas a uma evidência verificável e a um teste de aceite antes da publicação.
5. Revisar esta matriz em toda mudança relevante de produto.
