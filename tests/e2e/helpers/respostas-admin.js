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

// Fluxo de caixa projetado: 30 dias a partir de 15/01/2026, agrupados por semana.
const SEMANAS = [
  ["2026-01-15", "2026-01-21"], ["2026-01-22", "2026-01-28"], ["2026-01-29", "2026-02-04"],
  ["2026-02-05", "2026-02-11"], ["2026-02-12", "2026-02-14"],
];
function cenarioFluxo(entradas, saidas, saldoInicial) {
  let saldo = saldoInicial;
  const periodos = SEMANAS.map(([inicio, fim], i) => {
    const liquido = entradas[i] - saidas[i];
    saldo += liquido;
    return {
      inicio, fim, entradas: entradas[i].toFixed(2), saidas: saidas[i].toFixed(2),
      liquido: liquido.toFixed(2), saldo_final: saldo.toFixed(2), negativo: saldo < 0,
    };
  });
  const soma = (lista) => lista.reduce((total, valor) => total + valor, 0);
  const menor = periodos.reduce((anterior, atual) => (Number(atual.saldo_final) < Number(anterior.saldo_final) ? atual : anterior));
  return {
    periodos,
    totais: {
      entradas: soma(entradas).toFixed(2), saidas: soma(saidas).toFixed(2),
      liquido: (soma(entradas) - soma(saidas)).toFixed(2), saldo_final: saldo.toFixed(2),
    },
    menor_saldo: { valor: menor.saldo_final, inicio: menor.inicio, fim: menor.fim },
    primeiro_saldo_negativo: null,
  };
}
const SAIDAS_FLUXO = [1200, 3100, 1800, 2600, 400];
const FLUXO = {
  "/v1/admin/financeiro/fluxo-caixa/previsto-realizado": {
    inicio: "2026-01-01", fim: "2026-01-15", agrupamento: "mes",
    periodos: [{
      inicio: "2026-01-01", fim: "2026-01-15",
      previsto_entradas: "5000.00", previsto_saidas: "1800.00", realizado_entradas: "4200.00", realizado_saidas: "1500.00",
      resultado_previsto: "3200.00", resultado_realizado: "2700.00", diferenca: "-500.00",
      execucao_entradas_pct: "84.0", execucao_saidas_pct: "83.3",
    }],
    totais: {
      previsto_entradas: "5000.00", previsto_saidas: "1800.00", realizado_entradas: "4200.00", realizado_saidas: "1500.00",
      resultado_previsto: "3200.00", resultado_realizado: "2700.00", diferenca: "-500.00",
      execucao_entradas_pct: "84.0", execucao_saidas_pct: "83.3",
    },
    vencido_em_aberto: { receber: { quantidade: 1, valor: "900.00" }, pagar: { quantidade: 0, valor: "0" } },
  },
  "/v1/admin/financeiro/fluxo-caixa/realizado": {
    inicio: "2026-01-01", fim: "2026-01-15", agrupamento: "mes", saldo_inicial: "0.00",
    quantidade: { receber: 3, pagar: 2 },
    periodos: [{
      inicio: "2026-01-01", fim: "2026-01-15", entradas: "4200.00", saidas: "1500.00",
      liquido: "2700.00", saldo_final: "2700.00", negativo: false,
    }],
    totais: { entradas: "4200.00", saidas: "1500.00", liquido: "2700.00", saldo_final: "2700.00" },
  },
  "/v1/admin/financeiro/fluxo-caixa": {
    referencia: "2026-01-15", fim: "2026-02-14", dias: 30, agrupamento: "semana", saldo_inicial: "12000.00",
    parametros: { atraso_dias: 15, reducao_pct: "10.00", antecipacao_dias: 7, aumento_pct: "5.00" },
    total_parcelas: 11,
    vencidas: { receber: { quantidade: 1, valor: "900.00" }, pagar: { quantidade: 0, valor: "0" } },
    cenarios: {
      base: cenarioFluxo([900, 4200, 2500, 1800, 0], SAIDAS_FLUXO, 12000),
      conservador: cenarioFluxo([0, 810, 3780, 2250, 810], SAIDAS_FLUXO, 12000),
      otimista: cenarioFluxo([1350, 4410, 2625, 1890, 0], SAIDAS_FLUXO, 12000),
    },
  },
};

module.exports = { ...PRODUCAO, ...PAINEL, ...LEADS, ...CRM, ...JURIDICO, ...FLUXO };
