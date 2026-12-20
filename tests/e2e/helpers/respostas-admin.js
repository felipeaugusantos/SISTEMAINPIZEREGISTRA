// Respostas simuladas das telas administrativas usadas pelos specs visuais e de
// acessibilidade. Sem elas o auxiliar hermético devolve `{}` e várias telas quebram
// ao ler campos ausentes (ex.: `.map` de lista inexistente), e a imagem de referência
// congelaria a mensagem de erro. Datas relativas ao relógio fixado em preparar().
const ISO = "2026-01-14T12:00:00-03:00";

const PRODUCAO = {
  "/v1/admin/producao": {
    ambiente: "produção", requisicoes_24h: 1240, taxa_erros_24h: 0.012, duracao_media_ms_24h: 182,
    taxa_divergencia: 0.03, relatorios_versionados: 14, pesquisas_com_versao: 9,
    auditoria: [
      { criado_em: ISO, ator: "Equipe teste", acao: "versao.publicar", recurso: "versoes_sistema/12", sucesso: true, status_http: 200 },
      { criado_em: ISO, ator: "Equipe teste", acao: "aviso.criar", recurso: "avisos/3", sucesso: false, status_http: 422 },
    ],
    auditoria_total: 2, auditoria_deslocamento: 0,
  },
  "/v1/admin/producao/avisos": [],
};

const PAINEL = {
  "/v1/admin/rpi": {
    status_rotulo: "Em dia", status_cor: "verde", ultima_rpi_oficial: 2870, ultima_rpi_local: 2870, edicoes_atraso: 0,
    proxima_verificacao_em: "2026-01-16T09:00:00-03:00", ultima_verificacao_em: ISO, falhas_consecutivas: 0,
    heartbeat_em: ISO, saude: { api: true, banco: true, sincronizador: true },
    execucao_atual: null, historico: [], ultimo_erro: null,
  },
};

const LEAD = {
  id: 1, nome: "Maria Souza", empresa: "Padaria Pão Quente", email: "maria@example.com", telefone: "16999990000",
  status: "novo", total_pesquisas: 1, relatorios_completos_gerados: 1, risco_mais_alto: "baixo", risco_mais_alto_pontuacao: 12, tags: [], criado_em: ISO,
  pesquisas: [{ id: "r1", marca: "PÃO QUENTE", criado_em: ISO, risco_nivel: "baixo", risco_pontuacao: 12, relatorio_completo_gerado: true, relatorio_completo_gerado_em: ISO }],
};
const LEADS = {
  "/v1/admin/leads": {
    itens: [LEAD], total: 1, total_global: 1, pesquisas_total: 1, deslocamento: 0, tem_mais: false,
    por_status: { novo: 1 }, acoes: { gerenciar: true },
  },
};

const CRM = {
  "/v1/admin/crm/referencias": {
    canais: [{ id: "whatsapp", nome: "WhatsApp" }, { id: "email", nome: "E-mail" }],
    operadores: [{ id: 1, nome: "Equipe teste" }], status_clientes: [{ id: "novo", nome: "Novo" }],
    tipos_lembrete: [{ id: "retorno", nome: "Retorno" }], prioridades: [{ id: "media", nome: "Média" }], clientes: [],
  },
  "/v1/admin/crm/historico": { itens: [], total: 0, deslocamento: 0, tem_mais: false, por_canal: {} },
  "/v1/admin/leads-dashboard": { tempo_medio_primeiro_atendimento_horas: 0, leads_sem_atendimento: 0 },
  "/v1/admin/crm/lembretes": {
    itens: [], total: 0, deslocamento: 0, tem_mais: false, acoes: { gerenciar: true }, metricas: { vencidos: 0, proximos_7_dias: 0, pendentes: 0, cadastros_para_atualizar: 0 }, cadastros_para_atualizar: [],
  },
};

const JURIDICO = {
  "/v1/admin/juridico/referencias": {
    acoes: { gerenciar: true, governar_regras: false, confirmar_critico: false },
    usuarios: [{ id: 1, nome: "Equipe teste" }], tipos: [{ id: "resposta", nome: "Resposta" }], processos: [],
  },
  "/v1/admin/juridico/painel": {
    acoes: { gerenciar: true, confirmar_critico: false },
    metricas: { vencidos: 0, vence_hoje: 0, proximos_7_dias: 0, aguardando_confirmacao: 0, total: 0 },
    notificacoes: [], prazos: [],
    paginacao: { pagina: 1, total_paginas: 1, total_clientes: 0, tem_anterior: false, tem_proxima: false }, historico: [],
  },
  "/v1/admin/juridico/encaminhamentos": { itens: [], metricas: { novos: 0 } },
  "/v1/admin/juridico/regras-prazo": [],
  "/v1/admin/juridico/calendario/excecoes": [],
  "/v1/admin/juridico/politica": {
    configurada: true, exigir_responsavel_confirmacao: true, exigir_checklist_conclusao: true,
    exigir_evidencia_conclusao: false, exigir_segunda_pessoa_critico: false, margem_operacional_dias: 2,
  },
  "/v1/admin/juridico/motor/execucoes": { execucoes: [] },
  "/v1/admin/juridico/estabilizacao": {
    contagens: {
      ativos: 0, sem_responsavel: 0, aguardando_confirmacao: 0, aguardando_confirmacao_mais_7_dias: 0, vencidos: 0, criticos: 0,
    },
    bloqueios: [],
  },
  "/v1/admin/juridico/comunicacao": { status: {}, itens: [] },
  "/v1/admin/juridico/indicadores": {
    periodo_dias: 90, taxa_cumprimento: { percentual_no_prazo: null, total_concluidos: 0 },
    taxa_escalonamento: {}, tempo_medio_confirmacao_horas: null, carga_por_responsavel: [],
  },
};

module.exports = { ...PRODUCAO, ...PAINEL, ...LEADS, ...CRM, ...JURIDICO };
