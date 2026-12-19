// Detalhes e rastreamento do registro (Trâmite INPI) -- Portal do Cliente.
// Somente leitura: reaproveita endpoints GET existentes
// (/v1/portal/processos, /v1/portal/resumo, /v1/processos/{numero}) e os
// downloads já existentes de documentos. Nenhuma rota/ID/data-* anterior mudou.
// CSP style-src 'self': posições por classe (.zr-pos-N/.zr-fill-N), sem atributo inline.
(() => {
  const dialog = document.querySelector("#processo-detalhe");
  if (!dialog) return;
  const $ = (sel) => dialog.querySelector(sel);
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[c]));

  const ETAPAS = ["Início", "Coleta de Infos", "Conferência", "Pagamento da Taxa", "Formulário e Tese", "Protocolo", "Aguardando Publicação", "Exame Formal", "Oposição", "Exame de Mérito", "Decisão"];
  // Processo já consta no INPI (protocolado): etapa derivada de situacao_normalizada.
  const ETAPA_POR_SITUACAO = {
    nao_classificada: 6, publicada: 8, oposicao: 8,
    em_exame: 9, exigencia: 9, suspensa: 9, recurso: 9, recurso_decidido: 9, peticao_decidida: 9,
    deferida: 10, deferida_parcial: 10, registrada: 10, indeferida: 10, extinta: 10, cancelada: 10,
  };
  // Desfechos que encerram o pedido sem registro: a régua é ocultada e um aviso substitui o progresso.
  const AVISO_TERMINAL = { arquivada: "Pedido definitivamente arquivado", inexistente: "Pedido considerado inexistente" };
  const ROTULO_DOC = { gru: "GRU", protocolo: "Comprovante de Protocolo", comprovante_protocolo: "Comprovante de Protocolo", rpi: "RPI", certificado: "Certificado de Registro", procuracao: "Procuração" };

  const fmtData = (v) => {
    if (!v) return "Não informada";
    const d = new Date(/^\d{4}-\d{2}-\d{2}$/.test(v) ? `${v}T00:00:00Z` : v);
    return Number.isNaN(d.getTime()) ? "Não informada" : new Intl.DateTimeFormat("pt-BR", { timeZone: "UTC" }).format(d);
  };
  const fmtDataHora = (v) => {
    const d = v ? new Date(v) : null;
    return d && !Number.isNaN(d.getTime()) ? new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short", timeZone: "America/Sao_Paulo" }).format(d) : "Não informada";
  };
  const getJson = async (url) => {
    const r = await fetch(url, { credentials: "same-origin" });
    if (!r.ok) throw new Error(String(r.status));
    return r.json();
  };

  function avisoTerminal(proc, publico) {
    if (AVISO_TERMINAL[proc.situacao_normalizada]) return AVISO_TERMINAL[proc.situacao_normalizada];
    const texto = `${proc.situacao || ""} ${publico?.situacao || ""}`.toLowerCase();
    if (texto.includes("arquivad")) return AVISO_TERMINAL.arquivada;
    if (texto.includes("inexistente")) return AVISO_TERMINAL.inexistente;
    return null;
  }

  function renderRegua(etapa, aviso, logoUrl) {
    $("#zr-track-wrap").hidden = Boolean(aviso);
    $("#zr-proc-arquivado").hidden = !aviso;
    if (aviso) { $("#zr-proc-arquivado").textContent = `⚠ ${aviso}`; return; }
    const pct = etapa * 10;
    $("#zr-fill").className = `zr-fill zr-fill-${pct}`;
    $("#zr-rocket").className = `zr-rocket zr-pos-${pct}`;
    const logo = $("#zr-rocket-logo");
    if (logoUrl) { logo.src = logoUrl; logo.hidden = false; $("#zr-rocket-r").hidden = true; }
    else { logo.hidden = true; logo.removeAttribute("src"); $("#zr-rocket-r").hidden = false; }
    $("#zr-steps").innerHTML = ETAPAS.map((nome, i) => {
      const estado = i < etapa ? "is-feita" : i === etapa ? "is-atual" : "is-futura";
      return `<li class="zr-step ${estado} zr-pos-${i * 10}"${i === etapa ? ' aria-current="step"' : ""}><span class="zr-dot" aria-hidden="true">${i < etapa ? "✓" : i + 1}</span><span class="zr-step-nome">${esc(nome)}</span></li>`;
    }).join("");
    // Mantém a etapa atual visível em telas estreitas (régua rola na horizontal).
    const area = $(".zr-track-scroll");
    requestAnimationFrame(() => { area.scrollLeft = Math.max(0, (area.scrollWidth - 80) * (pct / 100) - area.clientWidth / 2); });
    $("#zr-track-legenda").textContent = `Etapa ${etapa + 1} de ${ETAPAS.length}: ${ETAPAS[etapa]} (${pct}%)`;
  }

  function card(rotulo, valor, destaque) {
    return `<div class="zr-info-card${destaque ? " is-destaque" : ""}"><span>${esc(rotulo)}</span><strong>${esc(valor)}</strong></div>`;
  }

  function renderInfo(proc, publico) {
    const classes = (publico?.classificacoes || []).filter((c) => c.sistema === "nice").map((c) => c.codigo);
    const protocolo = proc.numero_protocolo || publico?.numero_protocolo;
    const horario = proc.horario_protocolo || publico?.horario_protocolo;
    const cards = [
      card("Número do processo", proc.numero),
      protocolo ? card("Número do protocolo", protocolo) : "",
      protocolo && horario ? card("Horário do protocolo", fmtDataHora(horario)) : "",
      card("Data do pedido (depósito)", fmtData(publico?.data_deposito)),
      card("Apresentação", publico?.apresentacao || "Não informada"),
      card("Classe NCL", classes.length ? [...new Set(classes)].join(", ") : "Não informada"),
      card("Última atualização", fmtDataHora(publico?.atualizado_em)),
      card("Situação / status", proc.situacao || proc.etapa || "Não informada", true),
    ];
    $("#zr-info").innerHTML = cards.join("");
  }

  function renderHistorico(publico) {
    const movs = publico?.movimentacoes || [];
    $("#zr-hist").innerHTML = movs.length
      ? movs.map((m) => `<li><time datetime="${esc(m.data_rpi)}">${esc(fmtData(m.data_rpi))}${m.numero_rpi ? ` · RPI ${esc(m.numero_rpi)}` : ""}</time><strong>${esc(m.titulo || m.descricao)}</strong>${m.titulo && m.descricao ? `<p>${esc(m.descricao)}</p>` : ""}${m.codigo_despacho ? `<p>Despacho ${esc(m.codigo_despacho)}</p>` : ""}</li>`).join("")
      : '<li><p class="zr-vazio">Nenhuma movimentação registrada até o momento.</p></li>';
  }

  function renderDocumentos(docs) {
    const liberados = (docs || []).filter((d) => d.tem_arquivo);
    $("#zr-docs").innerHTML = liberados.length
      ? liberados.map((d) => `<div class="zr-doc"><span><strong>${esc(ROTULO_DOC[String(d.tipo).toLowerCase()] || d.tipo)}</strong><small>${d.versao ? `Versão ${esc(d.versao)}` : "Documento oficial"}</small></span><a class="zr-pilula" href="/v1/portal/documentos/${encodeURIComponent(d.id)}/download" target="_blank" rel="noopener">Baixar PDF</a></div>`).join("")
      : '<p class="zr-vazio">Documentos aguardando aprovação interna para disponibilização.</p>';
  }

  // Cada abertura ganha um número de geração; respostas de aberturas anteriores são descartadas.
  let geracao = 0;
  async function abrir(numero) {
    const minha = ++geracao;
    $("#zr-proc-loading").hidden = false;
    $("#zr-proc-erro").hidden = true;
    $("#zr-proc-corpo").hidden = true;
    $("#zr-proc-subtitulo").textContent = `Processo ${numero}`;
    if (!dialog.open) dialog.showModal();
    try {
      const [lista, resumo, publico] = await Promise.all([
        getJson("/v1/portal/processos"),
        getJson("/v1/portal/resumo"),
        getJson(`/v1/processos/${encodeURIComponent(numero)}`).catch(() => null),
      ]);
      if (minha !== geracao) return;
      const proc = (lista.processos || []).find((p) => String(p.numero) === String(numero));
      if (!proc) throw new Error("not-found");
      $("#zr-proc-titulo").textContent = proc.titulo || "Detalhes do registro";
      const aviso = avisoTerminal(proc, publico);
      const etapa = ETAPA_POR_SITUACAO[proc.situacao_normalizada] ?? ETAPA_POR_SITUACAO.nao_classificada;
      renderRegua(etapa, aviso, resumo.lead?.logo_cliente_url || null);
      renderInfo(proc, publico);
      renderHistorico(publico);
      renderDocumentos(resumo.documentos);
      $("#zr-proc-corpo").hidden = false;
    } catch {
      if (minha !== geracao) return;
      $("#zr-proc-erro").textContent = "Não foi possível carregar os detalhes deste processo agora. Tente novamente em instantes.";
      $("#zr-proc-erro").hidden = false;
    } finally {
      if (minha === geracao) $("#zr-proc-loading").hidden = true;
    }
  }

  document.addEventListener("click", (event) => {
    const botao = event.target.closest("[data-processo-detalhe]");
    if (botao) abrir(botao.dataset.processoDetalhe);
  });
  $("#zr-proc-fechar").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => { geracao += 1; });
})();
