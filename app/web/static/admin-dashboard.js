const overviewMessage = document.querySelector("#overview-message");
const rpiActionMessage = document.querySelector("#rpi-action-message");
const syncNowButton = document.querySelector("#rpi-sync-now");

// Evita style.width inline (bloqueado pelo CSP style-src estrito): arredonda
// para o multiplo de 5 mais proximo e aplica a classe utilitaria .w-pct-N.
function setBarWidth(el, percentual) {
  const passo = Math.min(100, Math.max(0, Math.round((Number(percentual) || 0) / 5) * 5));
  el.className = el.className.replace(/\bw-pct-\d+\b/g, "").trim();
  el.classList.add(`w-pct-${passo}`);
}

// Permissões efetivas da sessão (mesma regra do cabeçalho). Sem sessão, não libera ação.
window.zrPode = async (chave) => {
  try {
    const user = await window.ZRAdminSession.load();
    return Array.isArray(user.permissoes_efetivas)
      ? user.permissoes_efetivas.includes(chave)
      : user.superadmin || user.perfil === "administrador" || (user.permissoes || []).includes(chave);
  } catch { return false; }
};

// Mensagem de erro com nova tentativa, usada pelas seções do painel.
window.zrErro = (elemento, texto, tentar) => {
  elemento.hidden = false;
  elemento.textContent = `${texto} `;
  elemento.className = "status-message error";
  const botao = document.createElement("button");
  botao.type = "button";
  botao.className = "secondary-button";
  botao.textContent = "Tentar novamente";
  botao.addEventListener("click", () => {
    elemento.textContent = "Carregando…";
    elemento.className = "status-message loading";
    tentar();
  });
  elemento.append(botao);
};

async function configureRecentExecutions() {
  const response = await fetch("/v1/auth/me");
  if (!response.ok) return;
  const user = await response.json();
  document.querySelector("#rpi-recent-executions").hidden = !["tech", "administrador"].includes(user.perfil);
}

function formatNumber(value) {
  return new Intl.NumberFormat("pt-BR").format(value ?? 0);
}

function formatDate(value, includeTime = true) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("pt-BR", {
    dateStyle: "short",
    ...(includeTime ? { timeStyle: "short" } : {}),
  }).format(new Date(value));
}

function formatDuration(seconds) {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const minutes = Math.floor(seconds / 60);
  const remaining = Math.round(seconds % 60);
  return `${minutes}min ${remaining}s`;
}

function escapeHtml(value) {
  const element = document.createElement("span");
  element.textContent = value ?? "";
  return element.innerHTML;
}

function statusLabel(status) {
  return {
    solicitada: "Na fila",
    verificando: "Verificando",
    importando: "Importando",
    concluida: "Concluída",
    sem_atualizacoes: "Sem novidades",
    falhou: "Falhou",
  }[status] || status;
}

async function loadOverview() {
  let response;
  try {
    response = await fetch("/v1/admin/resumo");
  } catch {
    throw new Error("Não foi possível atualizar os indicadores (falha de conexão -- tente novamente em alguns segundos).");
  }
  if (!response.ok) {
    const corpo = await response.json().catch(() => ({}));
    throw new Error(corpo.detail || `Não foi possível atualizar os indicadores (HTTP ${response.status}).`);
  }
  const data = await response.json();

  document.querySelector("#overview-searches").textContent = formatNumber(data.pesquisas_total);
  document.querySelector("#overview-leads").textContent = `${formatNumber(data.leads_total)} leads cadastrados`;
  document.querySelector("#overview-risks").textContent = formatNumber(data.riscos_calculados);
  document.querySelector("#overview-high-risks").textContent = `${formatNumber(data.riscos_elevados)} casos elevados`;
  renderTrend("#trend-searches", "Pesquisas", data.pesquisas_30d, data.pesquisas_30d_anteriores);
  renderTrend("#trend-leads", "Leads", data.leads_30d, data.leads_30d_anteriores);
  renderTrend("#trend-risks", "Riscos calculados", data.riscos_30d, data.riscos_30d_anteriores);
  renderTrend("#trend-high-risks", "Casos elevados", data.riscos_elevados_30d, data.riscos_elevados_30d_anteriores);
  document.querySelector("#overview-rpi").textContent = data.ultima_rpi ? `RPI ${data.ultima_rpi}` : "Sem importação";
  document.querySelector("#overview-high-renown").textContent = formatNumber(data.alto_renome_vigentes);
  document.querySelector("#priority-leads").textContent = formatNumber(data.leads_novos);
  document.querySelector("#priority-affinities").textContent = formatNumber(data.afinidades_pendentes);
  document.querySelector("#priority-risks").textContent = formatNumber(data.riscos_elevados);
  document.querySelector("#priority-reviews").textContent = formatNumber(data.riscos_pendentes_revisao);
  document.querySelector("#overview-model").textContent = "Motor determinístico e aprendizado supervisionado ativos";
  overviewMessage.textContent = "";
  overviewMessage.className = "status-message";
  document.querySelector(".system-live").lastChild.textContent = " Sistema operacional";
  document.querySelector(".system-live i").hidden = false;
}

// Tendência: fluxo dos últimos 30 dias contra os 30 anteriores.
function renderTrend(selector, rotulo, atual, anterior) {
  const el = document.querySelector(selector);
  if (!el) return;
  atual = Number(atual) || 0;
  anterior = Number(anterior) || 0;
  el.classList.remove("up", "down", "flat");
  if (!atual && !anterior) { el.hidden = true; return; }
  let texto;
  if (!anterior) {
    texto = `▲ ${formatNumber(atual)} nos últimos 30 dias`;
    el.classList.add("up");
  } else {
    const pct = Math.round(((atual - anterior) / anterior) * 100);
    const sentido = pct > 0 ? "up" : pct < 0 ? "down" : "flat";
    el.classList.add(sentido);
    texto = pct === 0 ? "● estável vs. 30 dias anteriores"
      : `${pct > 0 ? "▲" : "▼"} ${Math.abs(pct)}% vs. 30 dias anteriores`;
  }
  el.textContent = texto;
  el.setAttribute("aria-label", `${rotulo}: ${formatNumber(atual)} nos últimos 30 dias, ${formatNumber(anterior)} nos 30 dias anteriores`);
  el.hidden = false;
}

function formatCurrency(value) {
  return new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" }).format(value ?? 0);
}

function execCard({ url, icon, title, metrics }) {
  const cells = metrics
    .map(
      (m) =>
        `<div class="${m.tone ? `tone-${m.tone}` : ""}"><strong>${escapeHtml(m.value)}</strong><span>${escapeHtml(m.label)}</span></div>`,
    )
    .join("");
  return `<a class="exec-card" href="${url}"><div class="exec-card-head"><span aria-hidden="true">${icon}</span><h3>${escapeHtml(title)}</h3></div><div class="exec-card-metrics">${cells}</div></a>`;
}

function buildExecCards(data) {
  const cards = [];
  if (data.comercial) {
    const c = data.comercial;
    cards.push(execCard({
      url: c.url, icon: "AN", title: "Comercial",
      metrics: [
        { value: formatNumber(c.pesquisas_total), label: "Pesquisas" },
        { value: formatNumber(c.leads_novos), label: "Leads novos", tone: c.leads_novos ? "warn" : "" },
        { value: formatNumber(c.leads_total), label: "Leads totais" },
      ],
    }));
  }
  if (data.financeiro) {
    const f = data.financeiro;
    cards.push(execCard({
      url: f.url, icon: "FI", title: "Financeiro",
      metrics: [
        { value: formatCurrency(f.receber_aberto), label: "A receber" },
        { value: formatCurrency(f.pagar_aberto), label: "A pagar" },
        { value: formatCurrency(f.vencido), label: `Vencido (${formatNumber(f.parcelas_vencidas)})`, tone: f.vencido ? "danger" : "" },
      ],
    }));
  }
  if (data.juridico) {
    const j = data.juridico;
    cards.push(execCard({
      url: j.url, icon: "OJ", title: "Jurídico",
      metrics: [
        { value: formatNumber(j.vencidos), label: "Vencidos", tone: j.vencidos ? "danger" : "" },
        { value: formatNumber(j.proximos_7_dias), label: "Próx. 7 dias", tone: j.proximos_7_dias ? "warn" : "" },
        { value: formatNumber(j.aguardando_confirmacao), label: "A confirmar", tone: j.aguardando_confirmacao ? "warn" : "" },
      ],
    }));
  }
  if (data.risco) {
    const r = data.risco;
    cards.push(execCard({
      url: r.url, icon: "MR", title: "Risco",
      metrics: [
        { value: formatNumber(r.elevados), label: "Elevados", tone: r.elevados ? "danger" : "" },
        { value: formatNumber(r.pendentes_revisao), label: "Sem parecer", tone: r.pendentes_revisao ? "warn" : "" },
      ],
    }));
  }
  if (data.aprendizado) {
    const a = data.aprendizado;
    cards.push(execCard({
      url: a.url, icon: "AP", title: "Aprendizado",
      metrics: [
        { value: a.modelo_ativo ? "Ativo" : "Em sombra", label: "Modelo", tone: a.modelo_ativo ? "" : "warn" },
        { value: a.versao || "—", label: "Versão" },
      ],
    }));
  }
  return cards;
}

async function loadExecPanel() {
  const response = await fetch("/v1/admin/painel-executivo");
  if (response.status === 403) return;
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const data = await response.json();
  const cards = buildExecCards(data);
  document.querySelector("#exec-message").hidden = true;
  if (!cards.length) return;
  // Conteúdo montado apenas com literais e valores passados por escapeHtml/formatadores.
  document.querySelector("#exec-grid").innerHTML = cards.join("");
  document.querySelector("#exec-panel").hidden = false;
}

function flowPercent(value) {
  return value === null || value === undefined
    ? "Sem base"
    : new Intl.NumberFormat("pt-BR", { style: "percent", maximumFractionDigits: 1 }).format(value);
}

function flowHours(value) {
  if (value === null || value === undefined) return "Sem base";
  if (value < 24) return `${new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 }).format(value)} h`;
  return `${new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 }).format(value / 24)} dias`;
}

function flowRows(items) {
  if (!items.length) return '<p class="flow-empty">Sem dados suficientes no período.</p>';
  return items.map(([label, value, tone]) =>
    `<div class="${tone || ""}"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`,
  ).join("");
}

async function loadFlowIndicators() {
  const period = document.querySelector("#flow-period").value;
  const response = await fetch(`/v1/admin/indicadores-fluxo?dias=${encodeURIComponent(period)}`);
  if (response.status === 403) return;
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const data = await response.json();
  const max = Math.max(1, ...data.etapas.map((item) => item.total));
  document.querySelector("#flow-stages").innerHTML = data.etapas.map((item, index) => {
    const previousTotal = index ? data.etapas[index - 1].total : null;
    const conversion = previousTotal ? item.total / previousTotal : null;
    return `<article><div><span>${escapeHtml(item.label)}</span><strong>${formatNumber(item.total)}</strong></div><div class="flow-track"><i class="w-pct-${item.total ? Math.max(5, Math.round((item.total / max * 100) / 5) * 5) : 0}"></i></div>${index ? `<small>${flowPercent(conversion)} da etapa anterior</small>` : "<small>Base da coorte</small>"}</article>`;
  }).join("");

  const rates = data.taxas || {};
  document.querySelector("#flow-rates").innerHTML = flowRows([
    ["Aceite → pagamento", flowPercent(rates.aceite_pagamento)],
    ["Pagamento → jurídico", flowPercent(rates.pagamento_juridico)],
    ["Jurídico → protocolo", flowPercent(rates.juridico_protocolo)],
    ["Aceite → protocolo", flowPercent(rates.aceite_protocolo)],
  ].filter(([, value]) => value !== "Sem base"));

  const times = data.tempos_medios_horas || {};
  document.querySelector("#flow-times").innerHTML = flowRows([
    ["Até confirmar pagamento", flowHours(times.aceite_pagamento)],
    ["Até o jurídico receber", flowHours(times.pagamento_juridico)],
    ["Até protocolar", flowHours(times.juridico_protocolo)],
    ["Jornada completa", flowHours(times.aceite_protocolo)],
  ].filter(([, value]) => value !== "Sem base"));

  const bottlenecks = data.gargalos || {};
  document.querySelector("#flow-bottlenecks").innerHTML = flowRows([
    ["Aguardando pagamento", formatNumber(bottlenecks.aguardando_pagamento), bottlenecks.aguardando_pagamento ? "tone-warn" : ""],
    ["Aguardando recebimento jurídico", formatNumber(bottlenecks.aguardando_juridico), bottlenecks.aguardando_juridico ? "tone-warn" : ""],
    ["Aguardando protocolo", formatNumber(bottlenecks.aguardando_protocolo), bottlenecks.aguardando_protocolo ? "tone-danger" : ""],
  ].filter(([label]) => {
    const key = { "Aguardando pagamento": "aguardando_pagamento", "Aguardando recebimento jurídico": "aguardando_juridico", "Aguardando protocolo": "aguardando_protocolo" }[label];
    return Object.prototype.hasOwnProperty.call(bottlenecks, key);
  }));
  const message = document.querySelector("#flow-message");
  message.textContent = Object.prototype.hasOwnProperty.call(data, "valor_contratado")
    ? `${formatCurrency(data.valor_contratado)} contratados na coorte selecionada.`
    : `Indicadores da coorte dos últimos ${data.periodo_dias} dias.`;
  message.className = "status-message success";
  document.querySelector("#flow-indicators").hidden = false;
}

document.querySelector("#flow-period").addEventListener("change", () => {
  const message = document.querySelector("#flow-message");
  message.textContent = "Calculando indicadores…";
  message.className = "status-message loading";
  atualizarFluxo();
});

function atualizarFluxo() {
  loadFlowIndicators().catch(() => {
    document.querySelector("#flow-stages").innerHTML = "";
    ["#flow-rates", "#flow-times", "#flow-bottlenecks"].forEach((id) => { document.querySelector(id).innerHTML = ""; });
    window.zrErro(document.querySelector("#flow-message"), "Não foi possível calcular os indicadores.", atualizarFluxo);
    document.querySelector("#flow-indicators").hidden = false;
  });
}

function atualizarResumoExecutivo() {
  loadExecPanel().catch(() => {
    document.querySelector("#exec-grid").innerHTML = "";
    window.zrErro(document.querySelector("#exec-message"), "Não foi possível carregar o resumo executivo.", atualizarResumoExecutivo);
    document.querySelector("#exec-panel").hidden = false;
  });
}

// Achado do usuário (21/09/2026): "mensagem_portal" (mensagem não lida do
// cliente) virava "Sistema" aqui -- o rótulo era um binário jurídico/sistema
// que nunca previa uma terceira fonte.
const FONTE_LABELS = { juridico: "Jurídico", sistema: "Sistema", mensagem_portal: "Mensagem" };
function notifItem(item) {
  const sev = { info: "info", aviso: "warn", critico: "danger", critica: "danger" }[item.severidade] || "info";
  const fonte = FONTE_LABELS[item.fonte] || "Sistema";
  return `<li><a href="${item.url || "#"}" data-fonte="${item.fonte}" data-id="${item.id}" data-url="${item.url || ""}"><span class="notif-dot sev-${sev}" aria-hidden="true"></span><div><strong>${escapeHtml(item.titulo)}</strong><p>${escapeHtml(item.mensagem)}</p><small>${fonte} · ${formatDate(item.criado_em)}</small></div></a></li>`;
}

// Achado do usuário (21/09/2026): além do sino, avisar com uma notificação
// nativa do navegador/sistema quando chega mensagem nova do cliente --
// reaproveita o polling de 60s já existente (setInterval no fim do arquivo)
// em vez de criar um mecanismo novo. "Vistas" fica em localStorage pra não
// notificar de novo a cada poll nem depois de recarregar a página; falha
// silenciosa se localStorage não estiver disponível (modo privado etc.).
const CHAVE_MENSAGENS_NOTIFICADAS = "notif-mensagens-vistas";
function mensagensJaNotificadas() {
  try {
    return new Set(JSON.parse(localStorage.getItem(CHAVE_MENSAGENS_NOTIFICADAS) || "[]"));
  } catch { return new Set(); }
}
function notificarMensagensNovas(itens) {
  if (typeof Notification === "undefined" || Notification.permission !== "granted") return;
  const vistas = mensagensJaNotificadas();
  const pendentes = itens.filter((item) => item.fonte === "mensagem_portal" && !item.lida && !vistas.has(item.id));
  if (!pendentes.length) return;
  for (const item of pendentes) {
    const notificacao = new Notification(item.titulo, { body: item.mensagem, tag: `mensagem-portal-${item.id}` });
    notificacao.onclick = () => { window.focus(); if (item.url) window.location.href = item.url; };
    vistas.add(item.id);
  }
  try { localStorage.setItem(CHAVE_MENSAGENS_NOTIFICADAS, JSON.stringify([...vistas])); } catch { /* modo privado etc. */ }
}

async function loadNotifications() {
  const consultarAlertas = window.ZRAlertasOperacionais?.carregar
    ?? (() => fetch("/v1/admin/notificacoes/rotinas").then(response => response.ok ? response.json() : null));
  const [data, rotinas] = await Promise.all([
    fetch("/v1/admin/notificacoes").then(response => response.ok ? response.json() : null).catch(() => null),
    consultarAlertas().catch(() => null),
  ]);
  const badge = document.querySelector("#notif-badge");
  const count = document.querySelector("#notif-count");
  const list = document.querySelector("#notif-list");
  if (rotinas && Number.isSafeInteger(rotinas.total) && Array.isArray(rotinas.itens)) {
    document.querySelector("#notif-toggle").setAttribute("aria-label", rotinas.total ? `Notificações pendentes (${rotinas.total})` : "Notificações pendentes");
    badge.hidden = rotinas.total === 0;
    badge.textContent = rotinas.total > 99 ? "99+" : String(rotinas.total);
    count.textContent = rotinas.total === 0 ? "Tudo em dia" : `${rotinas.total} alerta(s) operacional(is) não lido(s)`;
    // Itens montados com literais + escapeHtml; URLs vêm de constantes do backend.
    list.innerHTML = rotinas.total
      ? rotinas.itens.map(notifItem).join("")
      : '<li class="notif-empty">Nenhum alerta operacional não lido.</li>';
  } else {
    count.textContent = "Não foi possível atualizar";
    if (!list.firstChild) list.innerHTML = '<li class="notif-empty">Não foi possível carregar os alertas agora.</li>';
  }
  // Avisos nativos de mensagens do portal continuam separados do sino.
  if (Array.isArray(data?.itens)) notificarMensagensNovas(data.itens);
}

const notifNativeToggle = document.querySelector("#notif-native-toggle");
if (notifNativeToggle) {
  const atualizarBotaoNativo = () => {
    const suportado = typeof Notification !== "undefined";
    notifNativeToggle.hidden = !suportado || Notification.permission !== "default";
  };
  notifNativeToggle.addEventListener("click", async () => {
    await Notification.requestPermission();
    atualizarBotaoNativo();
  });
  atualizarBotaoNativo();
}

const notifList = document.querySelector("#notif-list");
notifList.addEventListener("click", async (event) => {
  const link = event.target.closest("a[data-id]");
  if (!link) return;
  event.preventDefault();
  const { fonte, id, url } = link.dataset;
  try {
    await fetch(`/v1/admin/notificacoes/${encodeURIComponent(fonte)}/${encodeURIComponent(id)}/lida`, { method: "POST" });
  } catch (_) { /* segue para a tela mesmo se a marcação falhar */ }
  if (url) {
    window.location.href = url;
    return;
  }
  await loadNotifications().catch(() => {});
});

const notifToggle = document.querySelector("#notif-toggle");
const notifPanel = document.querySelector("#notif-panel");
notifToggle.addEventListener("click", (event) => {
  event.stopPropagation();
  const open = notifPanel.hidden;
  notifPanel.hidden = !open;
  notifToggle.setAttribute("aria-expanded", String(open));
  if (open) notifPanel.focus();
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || notifPanel.hidden) return;
  notifPanel.hidden = true;
  notifToggle.setAttribute("aria-expanded", "false");
  notifToggle.focus();
});
document.addEventListener("click", (event) => {
  if (!notifPanel.hidden && !event.target.closest(".notif-wrap")) {
    notifPanel.hidden = true;
    notifToggle.setAttribute("aria-expanded", "false");
  }
});

function renderHealth(id, healthy) {
  const element = document.querySelector(id);
  element.classList.toggle("healthy", healthy);
  element.classList.toggle("unhealthy", !healthy);
  const estado = healthy ? "operacional" : "com falha";
  element.title = estado;
  let texto = element.querySelector(".zr-so-leitor");
  if (!texto) {
    texto = document.createElement("span");
    texto.className = "zr-so-leitor";
    element.append(texto);
  }
  texto.textContent = `: ${estado}`;
}

function renderCurrent(item) {
  const panel = document.querySelector("#rpi-current");
  if (!item) {
    panel.hidden = true;
    return;
  }
  panel.hidden = false;
  const interval = item.rpi_inicio
    ? item.rpi_inicio === item.rpi_fim ? `RPI ${item.rpi_inicio}` : `RPIs ${item.rpi_inicio}–${item.rpi_fim}`
    : "Consultando portal oficial";
  document.querySelector("#rpi-current-title").textContent = item.rpi_atual
    ? `Importando RPI ${item.rpi_atual} · ${interval}`
    : interval;
  document.querySelector("#rpi-current-progress").textContent = `${item.progresso_percentual}%`;
  setBarWidth(document.querySelector("#rpi-progress-bar"), item.progresso_percentual);
  document.querySelector(".rpi-progress").setAttribute("aria-valuenow", String(item.progresso_percentual));
  document.querySelector("#rpi-current-message").textContent = item.mensagem || statusLabel(item.status);
  document.querySelector("#rpi-count-editions").textContent = `${item.edicoes_processadas}/${item.edicoes_total}`;
  document.querySelector("#rpi-count-records").textContent = formatNumber(item.registros_processados);
  document.querySelector("#rpi-count-holders").textContent = formatNumber(item.titulares_processados);
  document.querySelector("#rpi-count-classes").textContent = formatNumber(item.classes_processadas);
  document.querySelector("#rpi-count-movements").textContent = formatNumber(item.movimentacoes_processadas);
}

let historyItems = [];
let podeSincronizar = false;
let historicoDesenhado = "";
let rpiFalhou = false;
let rpiCarregada = false;
let historyPage = 0;
let HISTORY_PAGE_SIZE = 5;

const rpiHistoryPager = window.ZRPagination?.create({
  id: "rpi-history", previous: "#rpi-history-prev", next: "#rpi-history-next", container: "#rpi-history-pager", sizes: [5,10,20,50],
  get: () => ({offset: historyPage * HISTORY_PAGE_SIZE, limit: HISTORY_PAGE_SIZE}),
  set: value => { HISTORY_PAGE_SIZE = value.limit; historyPage = Math.floor(value.offset / value.limit); },
  load: () => renderHistory(historyItems),
});
function renderHistory(items) {
  historyItems = items || [];
  const body = document.querySelector("#rpi-history");
  const pager = document.querySelector("#rpi-history-pager");
  if (!historyItems.length) {
    body.innerHTML = '<tr><td colspan="7">Nenhuma execução registrada.</td></tr>';
    if (pager) pager.hidden = true;
    return;
  }
  const totalPaginas = Math.max(1, Math.ceil(historyItems.length / HISTORY_PAGE_SIZE));
  if (historyPage >= totalPaginas) historyPage = totalPaginas - 1;
  if (historyPage < 0) historyPage = 0;
  const inicio = historyPage * HISTORY_PAGE_SIZE;
  const pagina = historyItems.slice(inicio, inicio + HISTORY_PAGE_SIZE);
  if (pager) {
    pager.hidden = false;
    const info = pager.querySelector("#rpi-history-info");
    if (info) info.textContent = `Página ${historyPage + 1} de ${totalPaginas}`;
    const prev = pager.querySelector("#rpi-history-prev");
    const next = pager.querySelector("#rpi-history-next");
    if (prev) prev.disabled = historyPage === 0;
    if (next) next.disabled = historyPage >= totalPaginas - 1;
    rpiHistoryPager?.update(historyItems.length);
  }
  body.innerHTML = pagina.map((item) => {
    const interval = item.rpi_inicio
      ? item.rpi_inicio === item.rpi_fim ? `RPI ${item.rpi_inicio}` : `${item.rpi_inicio}–${item.rpi_fim}`
      : "—";
    const result = item.erro || item.mensagem || statusLabel(item.status);
    const retry = item.status === "falhou" && podeSincronizar
      ? `<button type="button" class="rpi-retry" data-execution-id="${item.id}">Tentar novamente</button>`
      : "";
    return `<tr>
      <td><strong>#${item.id}</strong><small>${formatDate(item.solicitado_em)}</small></td>
      <td>${escapeHtml(item.origem)}<small>${escapeHtml(item.solicitado_por || "sistema")}</small></td>
      <td>${interval}<small>${item.rpi_atual ? `Atual: ${item.rpi_atual}` : ""}</small></td>
      <td><span class="rpi-run-status ${item.status}">${escapeHtml(statusLabel(item.status))}</span><small title="${escapeHtml(result)}">${escapeHtml(result)}</small></td>
      <td>${formatNumber(item.registros_processados)}<small>${item.edicoes_processadas}/${item.edicoes_total} edições</small></td>
      <td>${formatDuration(item.duracao_segundos)}<small>${formatDate(item.finalizado_em)}</small></td>
      <td>${retry}</td>
    </tr>`;
  }).join("");
}

// Faixa de uma linha: o detalhe só abre sozinho quando o estado deixa de ser normal.
let rpiPrecisaAtencao = false;
function renderRpiSummary(data) {
  const partes = [
    data.ultima_rpi_local ? `RPI ${data.ultima_rpi_local} importada` : "Nenhuma RPI importada",
    data.edicoes_atraso ? `${data.edicoes_atraso} edição(ões) de atraso` : "sem atraso",
    `próxima verificação ${formatDate(data.proxima_verificacao_em)}`,
  ];
  document.querySelector("#rpi-summary").textContent = partes.join(" · ");
  const atencao = data.status_cor !== "verde" || Boolean(data.ultimo_erro) || Boolean(data.edicoes_atraso)
    || Number(data.falhas_consecutivas) > 0 || Object.values(data.saude || {}).some((ok) => !ok);
  if (atencao && !rpiPrecisaAtencao) document.querySelector("#rpi-details").open = true;
  rpiPrecisaAtencao = atencao;
}

async function loadRpiMonitor() {
  let response;
  try {
    response = await fetch("/v1/admin/rpi");
  } catch {
    // Falha de rede/conexão (nem chegou a ter uma resposta HTTP) -- ex.: o
    // usuário acessou a tela bem na janela curta em que um deploy recria o
    // container da api. Achado do usuário: a mensagem genérica antiga não
    // dava nenhuma pista sobre o motivo real da falha.
    throw new Error("Não foi possível carregar o monitoramento da RPI (falha de conexão -- tente novamente em alguns segundos).");
  }
  if (response.status === 403) {
    // Achado do usuário: quem não tem a permissão rpi.view (ex.: perfil
    // "operador") via a seção inteira aparecer vazia/com erro -- a seção
    // nem deveria existir pra esse usuário. O backend já é a fonte de
    // verdade sobre a permissão (403 = sem acesso); só escondemos aqui em
    // vez de duplicar a checagem de permissão no frontend.
    document.querySelector("#rpi-monitor").hidden = true;
    clearInterval(rpiTimer);
    return;
  }
  if (!response.ok) {
    const corpo = await response.json().catch(() => ({}));
    throw new Error(corpo.detail || `Não foi possível carregar o monitoramento da RPI (HTTP ${response.status}).`);
  }
  const data = await response.json();
  rpiCarregada = true;
  if (rpiFalhou) {
    rpiFalhou = false;
    rpiActionMessage.textContent = "";
    rpiActionMessage.className = "status-message";
  }
  podeSincronizar = await window.zrPode("rpi.sync");
  syncNowButton.hidden = !podeSincronizar;
  const badge = document.querySelector("#rpi-status-badge");
  badge.textContent = data.status_rotulo;
  badge.className = `rpi-status-badge ${data.status_cor}`;
  document.querySelector("#rpi-official").textContent = data.ultima_rpi_oficial ? `RPI ${data.ultima_rpi_oficial}` : "—";
  document.querySelector("#rpi-local").textContent = data.ultima_rpi_local ? `RPI ${data.ultima_rpi_local}` : "—";
  document.querySelector("#rpi-delay").textContent = data.edicoes_atraso
    ? `${data.edicoes_atraso} edição(ões) de atraso`
    : "Sem atraso";
  document.querySelector("#rpi-next").textContent = formatDate(data.proxima_verificacao_em);
  document.querySelector("#rpi-last-check").textContent = `Última: ${formatDate(data.ultima_verificacao_em)}`;
  document.querySelector("#rpi-failures").textContent = formatNumber(data.falhas_consecutivas);
  document.querySelector("#rpi-heartbeat").textContent = `Heartbeat: ${formatDate(data.heartbeat_em)}`;
  renderHealth("#rpi-health-api", data.saude.api);
  renderHealth("#rpi-health-db", data.saude.banco);
  renderHealth("#rpi-health-sync", data.saude.sincronizador);
  renderCurrent(data.execucao_atual);
  // Só redesenha quando muda: preserva o foco e o número de página digitado.
  const assinatura = JSON.stringify([data.historico, podeSincronizar]);
  if (assinatura !== historicoDesenhado) {
    historicoDesenhado = assinatura;
    renderHistory(data.historico);
  }
  renderRpiSummary(data);
  const errorBox = document.querySelector("#rpi-error");
  errorBox.hidden = !data.ultimo_erro;
  errorBox.textContent = data.ultimo_erro ? `Último erro: ${data.ultimo_erro}` : "";
  syncNowButton.disabled = Boolean(data.execucao_atual);
}

async function requestAction(url, successMessage) {
  rpiActionMessage.textContent = "Enviando solicitação…";
  rpiActionMessage.className = "status-message loading";
  const response = await fetch(url, { method: "POST" });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || "A operação não pôde ser executada.");
  rpiActionMessage.textContent = successMessage;
  rpiActionMessage.className = "status-message success";
  await loadRpiMonitor();
}

syncNowButton.addEventListener("click", () => {
  requestAction("/v1/admin/rpi/sincronizar", "Verificação adicionada à fila.").catch((error) => {
    rpiActionMessage.textContent = error.message;
    rpiActionMessage.className = "status-message error";
  });
});

document.querySelector("#rpi-history-prev")?.addEventListener("click", () => {
  if (historyPage > 0) { historyPage -= 1; renderHistory(historyItems); }
});
document.querySelector("#rpi-history-next")?.addEventListener("click", () => {
  if ((historyPage + 1) * HISTORY_PAGE_SIZE < historyItems.length) { historyPage += 1; renderHistory(historyItems); }
});

document.querySelector("#rpi-history").addEventListener("click", (event) => {
  const button = event.target.closest(".rpi-retry");
  if (!button) return;
  button.disabled = true;
  requestAction(
    `/v1/admin/rpi/sincronizacoes/${button.dataset.executionId}/tentar-novamente`,
    "Nova tentativa adicionada à fila.",
  ).catch((error) => {
    rpiActionMessage.textContent = error.message;
    rpiActionMessage.className = "status-message error";
    button.disabled = false;
  });
});

function atualizarIndicadores() {
  loadOverview().catch((error) => {
    window.zrErro(overviewMessage, error.message, atualizarIndicadores);
    document.querySelector(".system-live").lastChild.textContent = " Indicadores indisponíveis";
    document.querySelector(".system-live i").hidden = true;
    document.querySelector("#overview-model").textContent = "Não foi possível carregar os indicadores.";
  });
}
atualizarIndicadores();
atualizarResumoExecutivo();
atualizarFluxo();
loadNotifications().catch(() => {});
setInterval(() => loadNotifications().catch(() => {}), 60_000);
configureRecentExecutions().catch(() => {});
function atualizarRpi() {
  loadRpiMonitor().catch((error) => {
    // Evita repetir o aviso (e o anúncio no leitor de tela) a cada 10 segundos.
    if (rpiFalhou) return;
    rpiFalhou = true;
    if (!rpiCarregada) {
      const badge = document.querySelector("#rpi-status-badge");
      badge.textContent = "Indisponível";
      badge.className = "rpi-status-badge cinza";
      document.querySelector("#rpi-summary").textContent = "Status da RPI indisponível.";
    }
    window.zrErro(rpiActionMessage, rpiCarregada ? "Sem atualização: os dados abaixo podem estar desatualizados." : error.message, () => { rpiFalhou = false; atualizarRpi(); });
  });
}
const rpiTimer = setInterval(atualizarRpi, 10_000);
atualizarRpi();

// Seções recolhíveis da Visão geral. A escolha de cada pessoa fica salva no navegador;
// sem escolha, vale data-collapsed-default. Só o corpo some: o cabeçalho continua visível.
(function setupCollapsibleSections() {
  const KEY = "zr-overview-collapsed";
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch { saved = {}; }
  document.querySelectorAll("[data-collapsible]").forEach((section) => {
    const header = section.querySelector(":scope > header");
    if (!header) return;
    const id = section.dataset.collapsible;
    const title = header.querySelector("h2")?.textContent.trim() || "seção";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "section-toggle";
    const apply = (collapsed) => {
      section.classList.toggle("is-collapsed", collapsed);
      button.setAttribute("aria-expanded", String(!collapsed));
      button.setAttribute("aria-label", `${collapsed ? "Expandir" : "Recolher"} ${title}`);
      button.textContent = collapsed ? "Expandir" : "Recolher";
    };
    apply(id in saved ? Boolean(saved[id]) : section.hasAttribute("data-collapsed-default"));
    button.addEventListener("click", () => {
      const collapsed = !section.classList.contains("is-collapsed");
      apply(collapsed);
      saved[id] = collapsed;
      try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch { /* armazenamento indisponível */ }
    });
    header.append(button);
  });
})();
