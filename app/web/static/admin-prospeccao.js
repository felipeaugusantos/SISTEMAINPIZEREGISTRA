const state = { requestId: 0, offset: 0, pageSize: 20, statusLabels: {
  novo: "Novo", aprovado: "Aprovado", rejeitado: "Rejeitado", duplicado: "Duplicado", convertido_lead: "Convertido em lead",
  contato_email: "1º contato por e-mail", contato_whatsapp: "1º contato por WhatsApp",
}, pollingCampanhas: false, canManage: false, canConvert: false, canExport: false, supressoesOffset: 0, supressoesPageSize: 50 };
const TRIAGEM_LABELS = {
  nao_localizado: "Não localizado", resultado_semelhante: "Resultado semelhante",
  resultado_relevante_localizado: "Resultado relevante localizado", inconclusivo: "Inconclusivo",
  analise_humana_necessaria: "Análise humana necessária", ja_e_titular: "Já é titular da marca",
  possui_outra_marca_registrada: "Já possui outra marca registrada",
};
const MOTIVOS_DESCARTE = [
  ["ja_e_cliente", "Já é cliente"], ["fora_do_perfil", "Fora do perfil"],
  ["sem_contato_valido", "Sem contato válido"], ["cnae_incompativel", "CNAE incompatível"],
  ["ja_possui_marca_registrada", "Já possui marca registrada"], ["outro", "Outro"],
];
const message = document.querySelector("#prospeccao-message");

// Achado do usuário: filtro de UF (listagem e critério de campanha) era
// texto livre de valor único -- vira <select multiple> com as 27 UFs.
const UFS_BRASIL = [
  ["AC", "Acre"], ["AL", "Alagoas"], ["AP", "Amapá"], ["AM", "Amazonas"], ["BA", "Bahia"],
  ["CE", "Ceará"], ["DF", "Distrito Federal"], ["ES", "Espírito Santo"], ["GO", "Goiás"],
  ["MA", "Maranhão"], ["MT", "Mato Grosso"], ["MS", "Mato Grosso do Sul"], ["MG", "Minas Gerais"],
  ["PA", "Pará"], ["PB", "Paraíba"], ["PR", "Paraná"], ["PE", "Pernambuco"], ["PI", "Piauí"],
  ["RJ", "Rio de Janeiro"], ["RN", "Rio Grande do Norte"], ["RS", "Rio Grande do Sul"],
  ["RO", "Rondônia"], ["RR", "Roraima"], ["SC", "Santa Catarina"], ["SP", "São Paulo"],
  ["SE", "Sergipe"], ["TO", "Tocantins"],
];
function popularSelecionaresUf() {
  const opcoes = UFS_BRASIL.map(([sigla, nome]) => `<option value="${sigla}">${sigla} — ${nome}</option>`).join("");
  document.querySelectorAll(".prospeccao-uf-select").forEach(select => { select.innerHTML = opcoes; });
}

function escapeHtml(value) {
  const el = document.createElement("span"); el.textContent = value ?? ""; return el.innerHTML;
}
function formatDateTime(value) { return value ? new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" }).format(new Date(value)) : "—"; }
function formatDate(value) { return value ? new Intl.DateTimeFormat("pt-BR").format(new Date(`${value}T12:00:00`)) : "—"; }
function readableError(detail, fallback = "Não foi possível concluir a operação.") {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map(item => readableError(item, "")).filter(Boolean);
    return messages.join(" · ") || fallback;
  }
  if (detail && typeof detail === "object") return readableError(detail.message || detail.msg || detail.detail, fallback);
  return fallback;
}
function showMessage(text, kind = "success") {
  message.hidden = false;
  message.textContent = readableError(text, kind === "error" ? "Não foi possível concluir a operação." : "Operação concluída.");
  message.className = `status-message ${kind}`;
}
async function api(url, options = {}) {
  options.headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(readableError(data.detail, `Operação não concluída (${response.status})`));
  return data;
}

function statusBadge(status) {
  return `<span class="prospeccao-status-badge is-${escapeHtml(status)}">${escapeHtml(state.statusLabels[status] || status)}</span>`;
}
function triagemBadge(status) {
  if (!status) return `<span class="prospeccao-triagem-badge">Ainda não triado</span>`;
  return `<span class="prospeccao-triagem-badge is-${escapeHtml(status)}">${escapeHtml(TRIAGEM_LABELS[status] || status)}</span>`;
}
function scoreBadge(score) {
  if (score === null || score === undefined) return `<span class="prospeccao-score-badge">— sem score</span>`;
  const nivel = score >= 70 ? "alto" : score >= 40 ? "medio" : "baixo";
  return `<span class="prospeccao-score-badge is-${nivel}">${Math.round(score)}/100</span>`;
}

async function loadDashboard() {
  const data = await api("/v1/admin/prospeccao/dashboard?dias=30");
  const funil = data.funil || {};
  const total = Object.values(funil).reduce((sum, value) => sum + value, 0);
  const entries = [
    [total, "Total no radar", ""],
    [funil.novo || 0, "Novos", "novo"],
    [funil.aprovado || 0, "Aprovados", "aprovado"],
    [funil.convertido_lead || 0, "Convertidos em lead", "convertido_lead"],
    [funil.rejeitado || 0, "Rejeitados", "rejeitado"],
    [funil.duplicado || 0, "Duplicados", "duplicado"],
  ];
  const form = document.querySelector("#prospeccao-filter");
  const current = form.elements.status.value;
  document.querySelector("#prospeccao-metrics").innerHTML = entries.map(([value, label, filterValue]) => {
    const active = filterValue === current || (filterValue === "" && !current);
    return `<button class="prospeccao-metric ${active ? "is-active" : ""}" type="button" data-status-filter="${filterValue}" aria-pressed="${active}"><strong>${value}</strong><span>${label}</span></button>`;
  }).join("");
}

function campanhaStatusLabel(status) {
  return { rascunho: "Rascunho", ativa: "Coletando/ativa", pausada: "Pausada", concluida: "Concluída" }[status] || status;
}
function comoLista(valor) {
  // Campanhas criadas antes do multi-UF/cidade gravaram uma string única
  // em vez de lista no JSON de critérios -- aceita os dois formatos.
  if (!valor) return [];
  return Array.isArray(valor) ? valor : [valor];
}
function renderCampanhaCriterios(criterios) {
  const partes = [];
  if (criterios.cnae_principal) partes.push(`CNAE ${criterios.cnae_principal}`);
  const ufs = comoLista(criterios.uf);
  if (ufs.length) partes.push(ufs.join("/"));
  const cidades = comoLista(criterios.cidade);
  if (cidades.length) partes.push(cidades.join(", "));
  if (criterios.porte) partes.push(criterios.porte);
  if (criterios.data_abertura_de) partes.push(`a partir de ${formatDate(criterios.data_abertura_de)}`);
  return partes.length ? partes.map(escapeHtml).join(" · ") : "Sem filtro (todas as empresas ativas do cache)";
}
function popularFiltroCampanha(itens) {
  const select = document.querySelector("#prospeccao-filtro-campanha");
  const atual = select.value;
  select.innerHTML = `<option value="">Todas</option>` + itens.map(item => `<option value="${item.id}">${escapeHtml(item.nome)}</option>`).join("");
  if (itens.some(item => String(item.id) === atual)) select.value = atual;
}
async function loadCampanhas() {
  const data = await api("/v1/admin/prospeccao/campanhas");
  const tbody = document.querySelector("#campanhas-rows");
  popularFiltroCampanha(data.itens);
  if (!data.itens.length) {
    tbody.innerHTML = `<tr><td colspan="5" class="prospeccao-empty-cell">Nenhuma campanha criada ainda.</td></tr>`;
    return;
  }
  tbody.innerHTML = data.itens.map(item => `
    <tr data-id="${item.id}" data-status="${escapeHtml(item.status)}">
      <td><strong>${escapeHtml(item.nome)}</strong>${item.descricao ? `<br><small>${escapeHtml(item.descricao)}</small>` : ""}</td>
      <td>${renderCampanhaCriterios(item.criterios_busca || {})}</td>
      <td><span class="prospeccao-campanha-status is-${escapeHtml(item.status)}">${item.status === "ativa" ? `<span class="prospeccao-spinner" aria-hidden="true"></span>` : ""}${escapeHtml(campanhaStatusLabel(item.status))}</span></td>
      <td>${item.prospects_gerados}</td>
      <td>
        ${state.canManage ? `
        <button class="secondary-button" data-coletar type="button" ${item.status === "ativa" ? "disabled" : ""}>${item.status === "ativa" ? "Coletando…" : item.status === "concluida" ? "Coletar novamente" : "Coletar"}</button>
        ${item.status === "ativa" ? `<button class="secondary-button" data-cancelar-campanha type="button" title="Interrompe uma coleta travada, liberando a campanha para exclusão">Cancelar</button>` : ""}
        <button class="secondary-button" data-excluir-campanha type="button" ${item.status === "ativa" ? "disabled" : ""} title="${item.status === "ativa" ? "Não é possível excluir com coleta em andamento" : "Excluir campanha"}">Excluir</button>` : ""}
      </td>
    </tr>`).join("");
  iniciarPollingCampanhasSeNecessario();
}

// Ações assíncronas (verificar site / triar marca) só produzem resultado quando
// o worker conclui o job. Sem isso o botão volta igual após o "agendada" e o
// usuário clica de novo achando que nada aconteceu (achado da auditoria de
// 2026-10-27: cada clique extra é uma requisição a mais, mesmo que a
// idempotência do backend evite duplicar o job).
const acoesPendentes = new Map();
const ACAO_PENDENTE_TIMEOUT_MS = 90_000;
const ACAO_PENDENTE_POLL_MS = 3_000;
let acoesPendentesTimer = null;

function acaoPendenteConcluida(item, tipo) {
  if (tipo === "enriquecer") return Boolean(item.presenca_digital);
  if (tipo === "triar") return Boolean(item.triagem_marca_status);
  return true;
}

function agendarPollAcoesPendentes() {
  if (acoesPendentesTimer) return;
  acoesPendentesTimer = setInterval(async () => {
    for (const [id, pendente] of acoesPendentes) {
      if (Date.now() > pendente.expira) acoesPendentes.delete(id);
    }
    if (!acoesPendentes.size) {
      clearInterval(acoesPendentesTimer);
      acoesPendentesTimer = null;
      return;
    }
    try { await loadProspects(); }
    catch { /* O próximo ciclo tenta de novo; erros transientes não derrubam o polling. */ }
  }, ACAO_PENDENTE_POLL_MS);
}

function registrarAcaoPendente(id, tipo) {
  acoesPendentes.set(String(id), { tipo, expira: Date.now() + ACAO_PENDENTE_TIMEOUT_MS });
  agendarPollAcoesPendentes();
}

function botaoPendente(tipo, rotulo) {
  return `<button class="secondary-button" data-${tipo} type="button" disabled><span class="prospeccao-spinner" aria-hidden="true"></span>${rotulo}</button>`;
}

function prospectActions(item) {
  const botoes = [];
  botoes.push(`<button class="secondary-button" data-detalhe type="button">Detalhes</button>`);
  if (state.canConvert && item.status === "aprovado") botoes.push(`<button class="primary-button" data-converter type="button">Converter em lead</button>`);
  if (!state.canManage) return botoes.join("");
  if (["novo", "aprovado"].includes(item.status) && !item.empresa_crm_id && (item.email || item.telefone)) {
    botoes.push(`<button class="primary-button" data-contato type="button">Primeiro contato</button>`);
  }
  const pendente = acoesPendentes.get(String(item.id));
  if (pendente && !acaoPendenteConcluida(item, pendente.tipo)) {
    if (pendente.tipo === "enriquecer") botoes.push(botaoPendente("enriquecer", "Verificando site…"));
    if (pendente.tipo === "triar") botoes.push(botaoPendente("triar", "Triando marca…"));
  } else if (pendente) {
    acoesPendentes.delete(String(item.id));
    showMessage(pendente.tipo === "enriquecer" ? "Verificação de site concluída." : "Triagem de marca concluída.");
  }
  if (!item.presenca_digital && pendente?.tipo !== "enriquecer") botoes.push(`<button class="secondary-button" data-enriquecer type="button">Verificar site</button>`);
  if (!item.triagem_marca_status && pendente?.tipo !== "triar") botoes.push(`<button class="secondary-button" data-triar type="button">Triar marca</button>`);
  if (item.triagem_marca_status && item.score === null) botoes.push(`<button class="secondary-button" data-score type="button">Calcular score</button>`);
  if (item.status === "novo") {
    botoes.push(`<button class="secondary-button" data-aprovar type="button">Aprovar</button>`);
    if (item.triagem_marca_status === "ja_e_titular") {
      botoes.push(`<button class="secondary-button" data-descartar-ja-titular type="button" title="Prospect já consta como titular dessa marca -- confirme antes de descartar">Descartar (já tem marca)</button>`);
    }
    botoes.push(`<button class="secondary-button" data-rejeitar type="button">Rejeitar</button>`);
  }
  // Achado do usuário (08/09/2026): o botão aparecia também em status "novo",
  // mas o backend só converte quem já está "aprovado" (POST /converter-lead,
  // achado FASE5-9) -- clicar em "novo" sempre falhava com 422, dando a
  // impressão de que "não funciona". Só mostra quando pode de fato converter.
  return botoes.join("");
}
function renderProspects(data) {
  const target = document.querySelector("#prospeccao-list");
  if (!data.itens.length) { target.innerHTML = `<div class="prospeccao-empty">Nenhum prospect encontrado com esses filtros.</div>`; renderPagination(data); return; }
  target.innerHTML = data.itens.map(item => `
    <article class="prospeccao-item" data-id="${item.id}">
      <div class="prospeccao-identidade">
        <h3>${escapeHtml(item.nome_fantasia || item.razao_social)}</h3>
        <p>${escapeHtml(item.razao_social)}${item.cnpj ? ` · ${escapeHtml(item.cnpj)}` : ""}</p>
        <small>${[item.cidade, item.uf].filter(Boolean).map(escapeHtml).join("/") || "Localização não informada"}${item.cnae_principal ? ` · CNAE ${escapeHtml(item.cnae_principal)}${item.cnae_principal_descricao ? ` (${escapeHtml(item.cnae_principal_descricao)})` : ""}` : ""}</small>
        <small class="prospeccao-contato">${item.email ? escapeHtml(item.email) : "Sem e-mail"} · ${item.telefone ? escapeHtml(item.telefone) : "Sem telefone"}</small>
      </div>
      <div class="prospeccao-sinais">
        ${statusBadge(item.status)}
        ${scoreBadge(item.score)}
        ${triagemBadge(item.triagem_marca_status)}
      </div>
      <div class="prospeccao-acoes">${prospectActions(item)}</div>
    </article>`).join("");
  renderPagination(data);
}
const prospeccaoPager = window.ZRPagination?.create({
  id: "prospeccao", previous: "#prospeccao-prev", next: "#prospeccao-next", sizes: [20,50,100,200],
  get: () => ({offset: state.offset, limit: state.pageSize}),
  set: value => { state.offset = value.offset; state.pageSize = value.limit; },
  load: () => loadProspects(),

});
function renderPagination(data) {
  const nav = document.querySelector("#prospeccao-pagination");
  const totalPages = Math.max(1, Math.ceil(data.total / state.pageSize));
  const currentPage = Math.floor(state.offset / state.pageSize) + 1;
  nav.hidden = false;
  document.querySelector("#prospeccao-page-summary").textContent = `Página ${currentPage} de ${totalPages} · ${data.total} prospect(s)`;
  document.querySelector("#prospeccao-prev").disabled = state.offset === 0;
  document.querySelector("#prospeccao-next").disabled = currentPage >= totalPages;
  prospeccaoPager?.update(data.total);
}
function prospectFilterParams({ paginar = false } = {}) {
  // Achado do usuário: UF já vinha certo aqui (URLSearchParams a partir de
  // um FormData preserva múltiplos valores de um <select multiple>,
  // diferente de Object.fromEntries) -- só cidade precisa virar vários
  // parâmetros "cidade" a partir da lista separada por vírgula.
  const form = document.querySelector("#prospeccao-filter");
  const params = new URLSearchParams(new FormData(form));
  params.delete("cidade");
  (new FormData(form).get("cidade") || "").split(",").map(v => v.trim()).filter(Boolean)
    .forEach(cidade => params.append("cidade", cidade));
  [...params.entries()].forEach(([key, value]) => { if (!String(value).trim()) params.delete(key); });
  if (paginar) { params.set("limite", state.pageSize); params.set("deslocamento", state.offset); }
  return params;
}
function atualizarLinkExportacao() {
  const link = document.querySelector("#export-prospects");
  link.href = `/v1/admin/prospects/exportar.csv?${prospectFilterParams()}`;
  // O Excel respeita os mesmos filtros da tela.
  document.querySelector("#export-prospects-xlsx").href = `/v1/admin/prospects/exportar.xlsx?${prospectFilterParams()}`;
}
async function loadProspects() {
  const requestId = ++state.requestId;
  const read = () => api(`/v1/admin/prospects?${prospectFilterParams({ paginar: true })}`).catch(error => {
    if (requestId === state.requestId) throw error;
  });
  let data = await read();
  if (requestId !== state.requestId) return;
  // Se a última página esvaziou (ex.: o último item saiu do filtro depois de
  // aprovar/rejeitar/converter), recua para a última página válida e recarrega
  // -- evita "Página 2 de 1" com a lista vazia.
  if (data.itens.length === 0 && state.offset > 0) {
    state.offset = Math.max(0, (Math.ceil(data.total / state.pageSize) - 1) * state.pageSize);
    data = await read();
  }
  if (requestId !== state.requestId) return;
  renderProspects(data);
  atualizarLinkExportacao();
}
async function reloadAll() { await Promise.all([loadDashboard(), loadProspects()]); }

// --- Cache nacional de empresas (CNPJ/RFB) -- gatilho restrito a superadmin ---

const CACHE_RFB_STATUS_LABELS = { executando: "Em andamento", concluido: "Concluída", erro: "Falhou", cancelado: "Interrompida" };
let pollingCacheRfb = false;

function renderCacheRfbStatus(execucoes) {
  const alvo = document.querySelector("#cache-rfb-status");
  if (!execucoes.length) { alvo.innerHTML = "Nenhuma importação registrada ainda."; return; }
  const ultima = execucoes[0];
  const linhas = [
    `<strong>${escapeHtml(CACHE_RFB_STATUS_LABELS[ultima.status] || ultima.status)}</strong>${ultima.status === "executando" ? `<span class="prospeccao-spinner" aria-hidden="true"></span>` : ""}`,
    ultima.status === "executando" && ultima.percentual != null
      ? `<span class="cache-rfb-progresso" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${ultima.percentual}"><progress max="100" value="${ultima.percentual}"></progress> <strong>${ultima.percentual}%</strong></span>`
      : null,
    ultima.periodo ? `Período: ${escapeHtml(ultima.periodo)}` : null,
    ultima.etapa_atual ? `Etapa: ${escapeHtml(ultima.etapa_atual)}` : null,
    ultima.total_processados ? `${ultima.total_processados.toLocaleString("pt-BR")} processados, ${ultima.total_validos.toLocaleString("pt-BR")} válidos` : null,
    ultima.erro ? `<span class="status-message error inline">${escapeHtml(ultima.erro)}</span>` : null,
    `Solicitado por ${escapeHtml(ultima.solicitado_por || "—")} em ${formatDateTime(ultima.solicitado_em)}${ultima.concluido_em ? ` · concluído em ${formatDateTime(ultima.concluido_em)}` : ""}`,
  ].filter(Boolean);
  alvo.innerHTML = linhas.join("<br>");

  const botao = document.querySelector("#importar-cnpj-rfb");
  botao.disabled = ultima.status === "executando";
  botao.textContent = ultima.status === "executando" ? "Importando…" : "Importar agora";
  const parar = document.querySelector("#parar-importacao-cnpj-rfb");
  parar.hidden = ultima.status !== "executando";
  parar.dataset.execucaoId = ultima.id;

  if (ultima.status === "executando" && !pollingCacheRfb) {
    pollingCacheRfb = true;
    const intervalo = setInterval(async () => {
      try {
        const dados = await api("/v1/admin/prospeccao/importar-cnpj-rfb?limite=1");
        renderCacheRfbStatus(dados);
        if (dados[0]?.status !== "executando") {
          clearInterval(intervalo);
          pollingCacheRfb = false;
          if (dados[0]?.status === "cancelado") return; // a mensagem "Importação interrompida" já foi exibida
          showMessage(
            dados[0]?.status === "concluido"
              ? `Importação concluída: ${dados[0].total_validos.toLocaleString("pt-BR")} estabelecimentos válidos no cache.`
              : "Importação falhou — veja o detalhe no painel do cache nacional de empresas.",
            dados[0]?.status === "concluido" ? "success" : "error",
          );
        }
      } catch {
        clearInterval(intervalo);
        pollingCacheRfb = false;
      }
    }, 5000);
  }
}
async function loadCacheRfbStatus() {
  const dados = await api("/v1/admin/prospeccao/importar-cnpj-rfb?limite=1");
  renderCacheRfbStatus(dados);
}
async function configurarBotaoImportarCnpjRfb() {
  let usuario;
  try {
    usuario = await api("/v1/auth/me");
  } catch {
    document.querySelector("#cache-rfb-section").hidden = true;
    return;
  }
  // Achado P2 da Fase 16.1 (24/09/2026): um usuário só com prospeccao.view
  // (ex.: perfil auditor) via os botões de criar/remover supressão mesmo
  // sem permissão -- clicar só resultava em 403. Mesmo padrão de
  // admin-regras-automaticas.js/admin-financeiro-*.js.
  state.canManage = Boolean(
    usuario.superadmin || usuario.perfil === "administrador" || (usuario.permissoes || []).includes("prospeccao.manage"),
  );
  state.canConvert = Boolean(
    usuario.superadmin || usuario.perfil === "administrador" || (usuario.permissoes || []).includes("prospeccao.convert"),
  );
  state.canExport = Boolean(
    usuario.superadmin || usuario.perfil === "administrador" || (usuario.permissoes || []).includes("prospeccao.export"),
  );
  document.querySelector("#export-prospects").hidden = !state.canExport;
  document.querySelector("#export-prospects-xlsx").hidden = !state.canExport;
  document.querySelector("#open-supressao").hidden = !state.canManage;
  for (const id of ["open-manual", "open-import", "open-campanha", "open-politica"]) {
    document.getElementById(id).hidden = !state.canManage;
  }

  // Achado 16.2 da auditoria fina do Radar de Prospecção (24/09/2026):
  // GET /importar-cnpj-rfb agora é restrito a superadmin igual ao POST --
  // a seção inteira (não só o botão de disparar) só faz sentido, e só
  // responde sem 403, pra quem é superadmin. Achado P2 do Codex (PR #138):
  // isolado num try/catch próprio pra uma falha/travamento aqui não impedir
  // a inicialização de state.canManage acima, que não depende disso.
  document.querySelector("#cache-rfb-section").hidden = !usuario.superadmin;
  if (usuario.superadmin) {
    document.querySelector("#importar-cnpj-rfb").hidden = false;
    try {
      await loadCacheRfbStatus();
    } catch (error) { showMessage(error.message, "error"); }
  }
}
document.querySelector("#importar-cnpj-rfb").addEventListener("click", async () => {
  if (!confirm("Disparar a importação do cache nacional de empresas? É uma operação pesada (vários GB) e afeta todas as organizações da plataforma.")) return;
  try {
    await api("/v1/admin/prospeccao/importar-cnpj-rfb", { method: "POST", body: JSON.stringify({}) });
    showMessage("Importação disparada — acompanhe pelo painel do cache nacional de empresas, que atualiza sozinho.");
    await loadCacheRfbStatus();
  } catch (error) { showMessage(error.message, "error"); }
});

// Pedido do usuário (30/09/2026): interromper a importação pela tela.
document.querySelector("#parar-importacao-cnpj-rfb").addEventListener("click", async (evento) => {
  if (!confirm("Parar a importação do cache nacional? O que já foi gravado é mantido; a importação para ao terminar o arquivo atual.")) return;
  try {
    await api(`/v1/admin/prospeccao/importar-cnpj-rfb/${evento.currentTarget.dataset.execucaoId}/parar`, { method: "POST", body: "{}" });
    showMessage("Importação interrompida.");
    await loadCacheRfbStatus();
  } catch (error) { showMessage(error.message, "error"); }
});

function iniciarPollingCampanhasSeNecessario() {
  const temAtiva = document.querySelector('#campanhas-rows [data-status="ativa"]');
  if (!temAtiva || state.pollingCampanhas) return;
  state.pollingCampanhas = true;
  const intervalo = setInterval(async () => {
    try {
      await loadCampanhas(); // reentra aqui e chama iniciarPollingCampanhasSeNecessario() de novo -- não faz nada enquanto pollingCampanhas=true
      if (!document.querySelector('#campanhas-rows [data-status="ativa"]')) {
        clearInterval(intervalo);
        state.pollingCampanhas = false;
        showMessage("Coleta concluída — prospects novos já aparecem na lista.");
        await reloadAll();
      }
    } catch {
      clearInterval(intervalo);
      state.pollingCampanhas = false;
    }
  }, 4000);
}

function fatorLabel(regra) {
  return {
    SITUACAO_CADASTRAL_ATIVA: "Situação cadastral ativa", TEMPO_DE_ABERTURA: "Tempo de abertura",
    PRESENCA_DIGITAL_ATIVA: "Presença digital ativa", TRIAGEM_DE_MARCA: "Resultado da triagem de marca",
  }[regra] || regra;
}
async function abrirDetalhe(id) {
  const dialog = document.querySelector("#detalhe-dialog");
  const corpo = document.querySelector("#detalhe-corpo");
  corpo.innerHTML = `<p class="prospeccao-loading">Carregando…</p>`;
  dialog.showModal();
  try {
    const [prospect, timeline, triagens] = await Promise.all([
      api(`/v1/admin/prospects/${id}`), api(`/v1/admin/prospects/${id}/timeline`), api(`/v1/admin/prospects/${id}/triagens`),
    ]);
    document.querySelector("#detalhe-nome").textContent = prospect.nome_fantasia || prospect.razao_social;
    document.querySelector("#detalhe-status-badge").innerHTML = statusBadge(prospect.status);

    const presenca = prospect.presenca_digital
      ? (prospect.presenca_digital.ativo === null
          ? "Sem site cadastrado"
          : prospect.presenca_digital.ativo ? `Site ativo (HTTP ${prospect.presenca_digital.status_code})` : "Site fora do ar ou não respondeu")
      : "Ainda não verificado";

    const scoreFatores = (prospect.score_detalhe?.fatores || [])
      .map(fator => `<li>${escapeHtml(fatorLabel(fator.regra))}: <strong>+${fator.peso}</strong></li>`).join("") || "<li>Nenhum fator pontuado ainda.</li>";

    const triagemItens = triagens.itens.length
      ? triagens.itens.map(item => `<li><strong>${escapeHtml(TRIAGEM_LABELS[item.classificacao] || item.classificacao)}</strong> — ${escapeHtml(item.justificativa)}<br><small>Marca pesquisada: "${escapeHtml(item.marca_pesquisada)}" · ${formatDateTime(item.criado_em)}</small></li>`).join("")
      : "<li>Nenhuma triagem executada ainda.</li>";

    const timelineItens = timeline.itens.map(item => `<li><strong>${escapeHtml(state.statusLabels[item.status] || item.status)}</strong> — ${formatDateTime(item.entrou_em)}${item.por ? ` · ${escapeHtml(item.por)}` : ""}</li>`).join("");

    corpo.innerHTML = `
      <section class="prospeccao-detalhe-bloco">
        <h3>Contato</h3>
        <p>E-mail: ${prospect.email ? escapeHtml(prospect.email) : "não informado"}</p>
        <p>Telefone: ${prospect.telefone ? escapeHtml(prospect.telefone) : "não informado"}</p>
        <p>Site: ${prospect.site ? escapeHtml(prospect.site) : "não informado"}</p>
      </section>
      <section class="prospeccao-detalhe-bloco">
        <h3>Presença digital</h3><p>${escapeHtml(presenca)}</p>
      </section>
      <section class="prospeccao-detalhe-bloco">
        <h3>Score comercial ${scoreBadge(prospect.score)}</h3>
        <ul class="prospeccao-fatores">${scoreFatores}</ul>
      </section>
      <section class="prospeccao-detalhe-bloco">
        <h3>Triagem de marca</h3>
        <p class="prospeccao-disclaimer">${escapeHtml(triagens.disclaimer)}</p>
        <ul class="prospeccao-triagens">${triagemItens}</ul>
      </section>
      <section class="prospeccao-detalhe-bloco">
        <h3>Linha do tempo</h3>
        <ul class="prospeccao-timeline">${timelineItens}</ul>
      </section>`;
  } catch (error) {
    corpo.innerHTML = `<p class="status-message error">${escapeHtml(error.message)}</p>`;
  }
}

// --- Primeiro contato: um prospect por vez, texto revisado antes de sair ---
let contatoAtual = null;

// Mesma regra do servidor: a mensagem nunca sai sem o jeito de recusar novos contatos.
function comAvisoDeSaida(texto) {
  return texto.includes("SAIR") ? texto.trim() : `${texto.trim()}\n\nSe não quiser receber novos contatos, é só responder SAIR.`;
}

function atualizarLinkWhatsapp() {
  const link = document.querySelector("#contato-whatsapp");
  const disponivel = Boolean(contatoAtual?.whatsapp);
  link.hidden = !disponivel;
  if (disponivel) link.href = `https://wa.me/${contatoAtual.whatsapp}?text=${encodeURIComponent(comAvisoDeSaida(document.querySelector("#contato-form").elements.mensagem.value))}`;
}

async function abrirContato(id) {
  const dados = await api(`/v1/admin/prospects/${id}/primeiro-contato`);
  if (dados.bloqueio) { showMessage(dados.bloqueio, "error"); return; }
  contatoAtual = { id, ...dados };
  const form = document.querySelector("#contato-form");
  form.elements.assunto.value = dados.assunto;
  form.elements.mensagem.value = dados.mensagem;
  document.querySelector("#contato-historico").textContent = dados.contatos.length
    ? `Atenção: já houve contato — ${dados.contatos.map(c => `${c.canal} em ${formatDateTime(c.em)} (${c.por || "—"})`).join("; ")}.`
    : "Nenhum contato registrado ainda.";
  const enviar = document.querySelector("#contato-email");
  enviar.hidden = !dados.email || !dados.email_habilitado;
  enviar.textContent = `Enviar e-mail para ${dados.email || ""}`;
  atualizarLinkWhatsapp();
  document.querySelector("#contato-dialog").showModal();
}

async function registrarContato(canal) {
  const form = document.querySelector("#contato-form");
  await api(`/v1/admin/prospects/${contatoAtual.id}/primeiro-contato`, {
    method: "POST",
    body: JSON.stringify({ canal, assunto: form.elements.assunto.value, mensagem: form.elements.mensagem.value }),
  });
  document.querySelector("#contato-dialog").close();
}

document.querySelector("#contato-form").elements.mensagem.addEventListener("input", atualizarLinkWhatsapp);
for (const id of ["close-contato", "cancel-contato"]) {
  document.getElementById(id).addEventListener("click", () => document.querySelector("#contato-dialog").close());
}
// O link abre o WhatsApp pelo próprio clique (sem bloqueio de pop-up); o registro vai em seguida.
document.querySelector("#contato-whatsapp").addEventListener("click", async () => {
  try {
    await registrarContato("whatsapp");
    showMessage("WhatsApp aberto e contato registrado. Confira se a mensagem foi enviada.");
  } catch (error) { showMessage(error.message, "error"); }
});
document.querySelector("#contato-email").addEventListener("click", async event => {
  const botao = event.currentTarget;
  if (!confirm(`Enviar este e-mail para ${contatoAtual.email}?`)) return;
  botao.disabled = true;
  try {
    await registrarContato("email");
    showMessage("E-mail enviado e contato registrado.");
  } catch (error) {
    document.querySelector("#contato-historico").textContent = error.message;
  } finally { botao.disabled = false; }
});

document.querySelector("#prospeccao-list").addEventListener("click", async event => {
  const card = event.target.closest("[data-id]"); if (!card) return;
  const id = card.dataset.id;
  const button = event.target.closest("button"); if (!button) return;
  if (button.disabled) return;
  button.disabled = true;
  try {
    if (button.dataset.detalhe !== undefined) { await abrirDetalhe(id); return; }
    if (button.dataset.contato !== undefined) { await abrirContato(id); return; }
    if (button.dataset.enriquecer !== undefined) {
      registrarAcaoPendente(id, "enriquecer");
      button.disabled = true;
      button.innerHTML = `<span class="prospeccao-spinner" aria-hidden="true"></span>Verificando site…`;
      const resposta = await api(`/v1/admin/prospects/${id}/enriquecer`, { method: "POST" });
      if (resposta.cache) showMessage("Resultado da verificação de site recuperado do cache.");
      else showMessage("Verificação de site agendada — o resultado aparece no card em instantes.");
    }
    else if (button.dataset.triar !== undefined) {
      registrarAcaoPendente(id, "triar");
      button.disabled = true;
      button.innerHTML = `<span class="prospeccao-spinner" aria-hidden="true"></span>Triando marca…`;
      const resposta = await api(`/v1/admin/prospects/${id}/triar-marca`, { method: "POST" });
      showMessage(resposta.duplicado ? "Triagem de marca já estava agendada — aguardando o resultado." : "Triagem de marca agendada — o resultado aparece no card em instantes.");
    }
    else if (button.dataset.score !== undefined) { await api(`/v1/admin/prospects/${id}/calcular-score`, { method: "POST" }); showMessage("Cálculo de score agendado."); }
    else if (button.dataset.aprovar !== undefined) { await api(`/v1/admin/prospects/${id}/aprovar`, { method: "POST" }); showMessage("Prospect aprovado."); }
    else if (button.dataset.descartarJaTitular !== undefined) {
      if (!confirm("O prospect já consta como titular dessa marca -- descartar mesmo assim?")) return;
      await api(`/v1/admin/prospects/${id}`, { method: "PATCH", body: JSON.stringify({ status: "rejeitado", motivo_descarte: "ja_possui_marca_registrada" }) });
      showMessage("Prospect descartado (já possui marca registrada).");
    }
    else if (button.dataset.rejeitar !== undefined) {
      const motivo = prompt(`Motivo do descarte:\n${MOTIVOS_DESCARTE.map(([valor, label]) => `${valor} — ${label}`).join("\n")}`, "fora_do_perfil");
      if (!motivo) return;
      await api(`/v1/admin/prospects/${id}`, { method: "PATCH", body: JSON.stringify({ status: "rejeitado", motivo_descarte: motivo }) });
      showMessage("Prospect rejeitado.");
    } else if (button.dataset.converter !== undefined) {
      if (!confirm("Converter este prospect em lead?")) return;
      await api(`/v1/admin/prospects/${id}/converter-lead`, { method: "POST" });
      // Pedido do usuário (05/10/2026): permanecer na tela de prospecção após
      // converter, em vez de ir para a tela do lead. A lista recarrega abaixo
      // e o prospect passa a aparecer como "Convertido em lead".
      showMessage("Prospect convertido em lead.");
    } else return;
    await reloadAll();
  } catch (error) {
    showMessage(error.message, "error");
    // Em falha a ação pendente precisa sair da lista para o botão voltar clicável.
    if (button.dataset.enriquecer !== undefined || button.dataset.triar !== undefined) acoesPendentes.delete(String(id));
  }
  finally { button.disabled = false; }
});

document.querySelector("#prospeccao-metrics").addEventListener("click", event => {
  const button = event.target.closest("[data-status-filter]"); if (!button) return;
  document.querySelector("#prospeccao-filter").elements.status.value = button.dataset.statusFilter;
  state.offset = 0;
  loadProspects().then(loadDashboard).catch(error => showMessage(error.message, "error"));
});
document.querySelector("#prospeccao-filter").addEventListener("submit", event => {
  event.preventDefault(); state.offset = 0;
  loadProspects().then(loadDashboard).catch(error => showMessage(error.message, "error"));
});
document.querySelector("#prospeccao-prev").addEventListener("click", () => { state.offset = Math.max(0, state.offset - state.pageSize); loadProspects().catch(error => showMessage(error.message, "error")); });
document.querySelector("#prospeccao-next").addEventListener("click", () => { state.offset += state.pageSize; loadProspects().catch(error => showMessage(error.message, "error")); });

document.querySelector("#close-detalhe").addEventListener("click", () => document.querySelector("#detalhe-dialog").close());

const helpDialog = document.querySelector("#prospeccao-help");
document.querySelector("#prospeccao-help-open").addEventListener("click", () => helpDialog.showModal());
document.querySelector("#prospeccao-help-close").addEventListener("click", () => helpDialog.close());

const manualDialog = document.querySelector("#manual-dialog");
document.querySelector("#open-manual").addEventListener("click", () => { document.querySelector("#manual-form").reset(); manualDialog.showModal(); });
document.querySelector("#close-manual").addEventListener("click", () => manualDialog.close());
document.querySelector("#cancel-manual").addEventListener("click", () => manualDialog.close());
document.querySelector("#manual-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const values = Object.fromEntries(new FormData(form));
  try {
    await api("/v1/admin/prospects", { method: "POST", body: JSON.stringify({ ...values, cnpj: values.cnpj || null, nome_fantasia: values.nome_fantasia || null }) });
    showMessage("Prospect cadastrado."); manualDialog.close(); form.reset(); await reloadAll();
  } catch (error) { showMessage(error.message, "error"); }
});

const importDialog = document.querySelector("#import-dialog");
const importResult = document.querySelector("#import-result");
document.querySelector("#open-import").addEventListener("click", () => { importResult.hidden = true; document.querySelector("#import-form").reset(); importDialog.showModal(); });
document.querySelector("#close-import").addEventListener("click", () => importDialog.close());
document.querySelector("#cancel-import").addEventListener("click", () => importDialog.close());
document.querySelector("#import-form").addEventListener("submit", async event => {
  event.preventDefault();
  const file = document.querySelector("#import-file").files[0];
  if (!file) return;
  const submit = document.querySelector("#import-submit");
  submit.disabled = true; importResult.hidden = true;
  const body = new FormData(); body.append("arquivo", file);
  try {
    const response = await fetch("/v1/admin/prospects/importar", { method: "POST", body });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(readableError(data.detail, `Falha na importação (${response.status})`));
    importResult.hidden = false; importResult.className = "import-result success";
    importResult.innerHTML = `<strong>${data.criados} prospect(s) importado(s).</strong><ul><li>${data.duplicados} já existiam (radar, lead ou cliente)</li><li>${data.invalidos} linha(s) inválida(s)</li></ul>`;
    await reloadAll();
  } catch (error) { importResult.hidden = false; importResult.className = "import-result error"; importResult.textContent = error.message; }
  finally { submit.disabled = false; }
});

const campanhaDialog = document.querySelector("#campanha-dialog");
document.querySelector("#open-campanha").addEventListener("click", () => { document.querySelector("#campanha-form").reset(); campanhaDialog.showModal(); });
document.querySelector("#close-campanha").addEventListener("click", () => campanhaDialog.close());
document.querySelector("#cancel-campanha").addEventListener("click", () => campanhaDialog.close());
document.querySelector("#campanha-form").addEventListener("submit", async event => {
  event.preventDefault();
  const formData = new FormData(event.currentTarget);
  const values = Object.fromEntries(formData);
  const criterios_busca = {};
  ["cnae_principal", "porte", "data_abertura_de"].forEach(campo => { if (values[campo]) criterios_busca[campo] = values[campo]; });
  // Achado do usuário: UF/cidade passam a aceitar vários valores --
  // Object.fromEntries descarta tudo exceto o último valor de um
  // <select multiple>, por isso usa getAll() aqui.
  const ufsSelecionadas = formData.getAll("uf").map(v => v.trim().toUpperCase()).filter(Boolean);
  if (ufsSelecionadas.length) criterios_busca.uf = ufsSelecionadas;
  const cidadesInformadas = (values.cidade || "").split(",").map(v => v.trim()).filter(Boolean);
  if (cidadesInformadas.length) criterios_busca.cidade = cidadesInformadas;
  try {
    await api("/v1/admin/prospeccao/campanhas", {
      method: "POST",
      body: JSON.stringify({ nome: values.nome, descricao: values.descricao || null, criterios_busca, meta_prospects: Number(values.meta_prospects) || null }),
    });
    showMessage("Campanha criada."); campanhaDialog.close(); await loadCampanhas();
  } catch (error) { showMessage(error.message, "error"); }
});
document.querySelector("#campanhas-rows").addEventListener("click", async event => {
  const coletarButton = event.target.closest("[data-coletar]");
  if (coletarButton) {
    const id = coletarButton.closest("[data-id]").dataset.id;
    coletarButton.disabled = true;
    try {
      await api(`/v1/admin/prospeccao/campanhas/${id}/coletar`, { method: "POST" });
      showMessage("Coleta em andamento — acompanhe pelo status \"Coletando/ativa\" na lista abaixo, que atualiza sozinho.");
      await loadCampanhas();
    } catch (error) { showMessage(error.message, "error"); coletarButton.disabled = false; }
    return;
  }
  const cancelarButton = event.target.closest("[data-cancelar-campanha]");
  if (cancelarButton) {
    const row = cancelarButton.closest("[data-id]");
    const id = row.dataset.id;
    const nome = row.querySelector("strong")?.textContent || "esta campanha";
    if (!confirm(`Interromper a coleta de "${nome}"? Use isso quando a campanha ficar travada em "Coletando/ativa" sem progredir.`)) return;
    cancelarButton.disabled = true;
    try {
      await api(`/v1/admin/prospeccao/campanhas/${id}/cancelar`, { method: "POST" });
      showMessage("Coleta interrompida. A campanha já pode ser excluída ou coletada novamente.");
      await loadCampanhas();
    } catch (error) { showMessage(error.message, "error"); cancelarButton.disabled = false; }
    return;
  }
  const excluirButton = event.target.closest("[data-excluir-campanha]");
  if (excluirButton) {
    const row = excluirButton.closest("[data-id]");
    const id = row.dataset.id;
    const nome = row.querySelector("strong")?.textContent || "esta campanha";
    if (!confirm(`Excluir a campanha "${nome}"?`)) return;
    excluirButton.disabled = true;
    try {
      // As empresas coletadas só saem junto se a pessoa pedir: a segunda pergunta traz o número exato.
      const coletadas = (await api(`/v1/admin/prospects?campanha_id=${encodeURIComponent(id)}&limite=1`)).total || 0;
      const excluirProspects = coletadas > 0 && confirm(
        `Esta campanha coletou ${coletadas} empresa(s). Excluir também essas empresas do radar?\n\n` +
        "OK: exclui as empresas junto com a campanha (as que já viraram lead ou empresa no CRM são preservadas).\n" +
        "Cancelar: mantém as empresas no radar, só sem vínculo com a campanha.",
      );
      await api(`/v1/admin/prospeccao/campanhas/${id}${excluirProspects ? "?excluir_prospects=true" : ""}`, { method: "DELETE" });
      showMessage(excluirProspects ? "Campanha e empresas coletadas excluídas." : "Campanha excluída; as empresas continuam no radar.");
      await loadCampanhas();
      await reloadAll();  // atualiza também o painel (funil) e a lista
    } catch (error) { showMessage(error.message, "error"); excluirButton.disabled = false; }
  }
});

const politicaDialog = document.querySelector("#politica-dialog");
document.querySelector("#open-politica").addEventListener("click", async () => {
  try {
    const politica = await api("/v1/admin/prospeccao/politica");
    const form = document.querySelector("#politica-form");
    form.elements.aprovacao_automatica_ativa.checked = politica.aprovacao_automatica_ativa;
    form.elements.score_minimo_aprovacao.value = politica.score_minimo_aprovacao ?? "";
    politicaDialog.showModal();
  } catch (error) { showMessage(error.message, "error"); }
});
document.querySelector("#close-politica").addEventListener("click", () => politicaDialog.close());
document.querySelector("#cancel-politica").addEventListener("click", () => politicaDialog.close());
document.querySelector("#politica-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  try {
    await api("/v1/admin/prospeccao/politica", {
      method: "PUT",
      body: JSON.stringify({
        aprovacao_automatica_ativa: form.elements.aprovacao_automatica_ativa.checked,
        score_minimo_aprovacao: form.elements.score_minimo_aprovacao.value ? Number(form.elements.score_minimo_aprovacao.value) : null,
      }),
    });
    showMessage("Política de aprovação atualizada."); politicaDialog.close();
  } catch (error) { showMessage(error.message, "error"); }
});

// --- Fase 1 do roadmap pos-auditoria do CRM (06/09/2026): central de
// duplicidades e mesclagem assistida. ---

const CRITERIO_DUPLICATA_LABELS = { cnpj: "CNPJ", email: "E-mail", telefone: "Telefone" };

function renderDuplicatas(data) {
  const alvo = document.querySelector("#duplicatas-lista");
  if (!data.grupos.length) {
    alvo.innerHTML = `<p class="prospeccao-empty">Nenhuma duplicidade encontrada entre os prospects em aberto.</p>`;
    return;
  }
  alvo.innerHTML = data.grupos.map((grupo, indiceGrupo) => `
    <article class="prospeccao-duplicata-grupo">
      <h4>${escapeHtml(CRITERIO_DUPLICATA_LABELS[grupo.criterio] || grupo.criterio)}: ${escapeHtml(grupo.valor)}</h4>
      <ul class="prospeccao-duplicata-itens">
        ${grupo.itens.map(item => `
          <li>
            <div>
              <strong>${escapeHtml(item.nome_fantasia || item.razao_social)}</strong>
              <small>${escapeHtml(item.razao_social)}${item.cnpj ? ` · ${escapeHtml(item.cnpj)}` : ""} · ${escapeHtml(item.email || "sem e-mail")} · ${escapeHtml(item.telefone || "sem telefone")}</small>
            </div>
            ${state.canManage ? `<button class="secondary-button" type="button" data-manter-grupo="${indiceGrupo}" data-manter-id="${item.id}">Manter este e mesclar os outros</button>` : ""}
          </li>`).join("")}
      </ul>
    </article>`).join("");
  alvo.dataset.grupos = JSON.stringify(data.grupos);
}

async function loadDuplicatas() {
  const data = await api("/v1/admin/prospects/duplicatas");
  renderDuplicatas(data);
}

document.querySelector("#duplicatas-verificar").addEventListener("click", async () => {
  try { await loadDuplicatas(); } catch (error) { showMessage(error.message, "error"); }
});

document.querySelector("#duplicatas-lista").addEventListener("click", async event => {
  const botao = event.target.closest("button[data-manter-id]");
  if (!botao) return;
  const grupos = JSON.parse(document.querySelector("#duplicatas-lista").dataset.grupos || "[]");
  const grupo = grupos[Number(botao.dataset.manterGrupo)];
  const primarioId = Number(botao.dataset.manterId);
  const outrosIds = grupo.itens.map(item => item.id).filter(id => id !== primarioId);
  if (!confirm(`Mesclar ${outrosIds.length} prospect(s) dentro de "${grupo.itens.find(item => item.id === primarioId).razao_social}"? Os dados vazios do principal serão completados com os do(s) duplicado(s); o histórico é preservado.`)) return;
  try {
    for (const duplicadoId of outrosIds) {
      await api(`/v1/admin/prospects/${primarioId}/mesclar`, { method: "POST", body: JSON.stringify({ duplicado_id: duplicadoId }) });
    }
    showMessage("Prospects mesclados.");
    await Promise.all([loadDuplicatas(), loadProspects(), loadDashboard()]);
  } catch (error) { showMessage(error.message, "error"); }
});

// --- Fase 16.1 da auditoria fina do Radar de Prospecção (24/09/2026):
// lista de supressão (opt-out) tinha backend completo desde a Fase 5 mas
// nenhuma tela -- só dava pra usar via API direta. ---

function renderSupressoes(data) {
  const alvo = document.querySelector("#supressoes-lista");
  if (!data.itens.length) {
    alvo.innerHTML = `<p class="prospeccao-empty">Nenhuma supressão cadastrada ainda.</p>`;
  } else {
    alvo.innerHTML = `<ul class="prospeccao-supressoes-lista">${data.itens.map(item => `
      <li data-id="${item.id}">
        <div>
          <strong>${item.cnpj ? escapeHtml(item.cnpj) : escapeHtml(item.email)}</strong>
          ${item.cnpj && item.email ? ` · ${escapeHtml(item.email)}` : ""}
          ${item.motivo ? `<br><small>${escapeHtml(item.motivo)}</small>` : ""}
          <br><small>Adicionado por ${escapeHtml(item.criado_por)} em ${formatDateTime(item.criado_em)}</small>
        </div>
        ${state.canManage ? `<button class="secondary-button" data-remover-supressao type="button">Remover</button>` : ""}
      </li>`).join("")}</ul>`;
  }
  renderSupressoesPagination(data);
}
const supressoesPager = window.ZRPagination?.create({
  id: "supressoes", previous: "#supressoes-prev", next: "#supressoes-next", sizes: [20,50,100,200],
  get: () => ({offset: state.supressoesOffset, limit: state.supressoesPageSize}),
  set: value => { state.supressoesOffset = value.offset; state.supressoesPageSize = value.limit; },
  load: () => loadSupressoes(),

});
function renderSupressoesPagination(data) {
  const nav = document.querySelector("#supressoes-pagination");
  const totalPages = Math.max(1, Math.ceil(data.total / state.supressoesPageSize));
  const currentPage = Math.floor(state.supressoesOffset / state.supressoesPageSize) + 1;
  nav.hidden = false;
  document.querySelector("#supressoes-page-summary").textContent = `Página ${currentPage} de ${totalPages} · ${data.total} supressão(ões)`;
  document.querySelector("#supressoes-prev").disabled = state.supressoesOffset === 0;
  document.querySelector("#supressoes-next").disabled = currentPage >= totalPages;
  supressoesPager?.update(data.total);
}
async function loadSupressoes() {
  const data = await api(`/v1/admin/prospeccao/supressoes?limite=${state.supressoesPageSize}&deslocamento=${state.supressoesOffset}`);
  renderSupressoes(data);
}
document.querySelector("#supressoes-prev").addEventListener("click", () => {
  state.supressoesOffset = Math.max(0, state.supressoesOffset - state.supressoesPageSize);
  loadSupressoes().catch(error => showMessage(error.message, "error"));
});
document.querySelector("#supressoes-next").addEventListener("click", () => {
  state.supressoesOffset += state.supressoesPageSize;
  loadSupressoes().catch(error => showMessage(error.message, "error"));
});

const supressaoDialog = document.querySelector("#supressao-dialog");
document.querySelector("#open-supressao").addEventListener("click", () => { document.querySelector("#supressao-form").reset(); supressaoDialog.showModal(); });
document.querySelector("#close-supressao").addEventListener("click", () => supressaoDialog.close());
document.querySelector("#cancel-supressao").addEventListener("click", () => supressaoDialog.close());
document.querySelector("#supressao-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const values = Object.fromEntries(new FormData(form));
  if (!values.cnpj && !values.email) { showMessage("Informe pelo menos o CNPJ ou o e-mail.", "error"); return; }
  try {
    await api("/v1/admin/prospeccao/supressoes", {
      method: "POST",
      body: JSON.stringify({ cnpj: values.cnpj || null, email: values.email || null, motivo: values.motivo || null }),
    });
    showMessage("Supressão adicionada."); supressaoDialog.close(); form.reset();
    state.supressoesOffset = 0;
    await Promise.all([loadSupressoes(), loadProspects(), loadDashboard()]);
  } catch (error) { showMessage(error.message, "error"); }
});
document.querySelector("#supressoes-lista").addEventListener("click", async event => {
  const botao = event.target.closest("[data-remover-supressao]"); if (!botao) return;
  const id = botao.closest("[data-id]").dataset.id;
  if (!confirm("Remover esta supressão? O CNPJ/e-mail volta a poder ser prospectado normalmente.")) return;
  botao.disabled = true;
  try {
    await api(`/v1/admin/prospeccao/supressoes/${id}`, { method: "DELETE" });
    showMessage("Supressão removida.");
    await loadSupressoes();
  } catch (error) { showMessage(error.message, "error"); botao.disabled = false; }
});

document.querySelector("#prospeccao-clear").addEventListener("click", () => {
  document.querySelector("#prospeccao-filter").reset();
  state.offset = 0;
  reloadAll().catch(error => showMessage(error.message, "error"));
});
popularSelecionaresUf();
// configurarBotaoImportarCnpjRfb() precisa terminar antes de loadSupressoes()
// pra state.canManage já estar certo quando os botões de remover renderizarem.
configurarBotaoImportarCnpjRfb()
  .then(() => Promise.all([loadSupressoes(), loadDashboard(), loadCampanhas(), loadProspects()]))
  .catch(error => showMessage(error.message, "error"));
