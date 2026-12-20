const $ = (s) => document.querySelector(s);
const dataHora = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" });
const ROTULOS = { aberto: "Aberto", em_andamento: "Em andamento", aguardando_cliente: "Aguardando cliente", resolvido: "Resolvido", fechado: "Fechado" };
let chamadoAtual = null;

function esc(valor) {
  const no = document.createElement("span");
  no.textContent = valor ?? "";
  return no.innerHTML;
}
function mostrar(texto, tipo = "error") {
  const caixa = $("#chamados-mensagem");
  caixa.hidden = !texto;
  caixa.textContent = texto || "";
  caixa.className = `status-message ${tipo}`;
}
async function api(url, options = {}) {
  const resposta = await fetch(url, { headers: { "Content-Type": "application/json", ...(options.headers || {}) }, ...options });
  const dados = await resposta.json().catch(() => ({}));
  if (!resposta.ok) {
    const detalhe = Array.isArray(dados.detail) ? dados.detail.map((i) => i.msg).join(" · ") : dados.detail;
    throw new Error(detalhe || `Não foi possível concluir (${resposta.status})`);
  }
  return dados;
}
function fmt(valor) { return valor ? dataHora.format(new Date(valor)) : "—"; }

async function carregarIndicadores() {
  const d = await api("/v1/admin/chamados/indicadores");
  const itens = [
    ["Em aberto", d.abertos, ""],
    ["SLA vencido", d.sla_vencidos, d.sla_vencidos ? "alerta" : ""],
    ["Sem responsável", d.sem_responsavel, d.sem_responsavel ? "alerta" : ""],
    ["Aguardando cliente", d.por_status.aguardando_cliente, ""],
    ["Resolvidos", d.por_status.resolvido, ""],
  ];
  $("#chamados-indicadores").innerHTML = itens.map(([rotulo, valor, cls]) => `<div class="metrica ${cls}"><strong>${esc(valor)}</strong><span>${esc(rotulo)}</span></div>`).join("");
}
async function carregarLista() {
  const filtros = new FormData($("#chamados-filtros"));
  const params = new URLSearchParams();
  for (const [chave, valor] of filtros.entries()) if (valor) params.set(chave, valor);
  const { chamados } = await api(`/v1/admin/chamados?${params}`);
  $("#chamados-lista").innerHTML = chamados.map((c) => `
    <tr data-id="${c.id}">
      <td>${esc(c.numero)}</td>
      <td>${esc(c.assunto)}</td>
      <td><span class="chamado-selo ${esc(c.prioridade)}">${esc(c.prioridade)}</span></td>
      <td>${esc(ROTULOS[c.status] || c.status)}</td>
      <td>${c.sla_vencido ? '<span class="chamado-selo vencido">Vencido</span> ' : ""}${esc(fmt(c.prazo_resposta_em))}</td>
      <td>${esc(fmt(c.atualizado_em))}</td>
    </tr>`).join("") || '<tr><td colspan="6">Nenhum chamado encontrado.</td></tr>';
}
async function recarregar() {
  try { await Promise.all([carregarIndicadores(), carregarLista()]); mostrar(""); } catch (erro) { mostrar(erro.message); }
}
async function abrirChamado(id) {
  const c = await api(`/v1/admin/chamados/${id}`);
  chamadoAtual = c.id;
  $("#chamado-titulo").textContent = `${c.numero} · ${c.assunto}`;
  const edicao = $("#chamado-edicao");
  edicao.elements.status.value = c.status;
  edicao.elements.prioridade.value = c.prioridade;
  $("#chamado-conversa").innerHTML = c.respostas.map((r) => {
    const classe = r.interna ? "interna" : r.autor_tipo;
    const autor = r.interna ? "Nota interna" : r.autor_tipo === "cliente" ? (c.cliente_nome || "Cliente") : "Equipe";
    return `<p class="${esc(classe)}"><small>${esc(autor)} · ${esc(fmt(r.criado_em))}</small><br>${esc(r.mensagem)}</p>`;
  }).join("");
  if (!$("#chamado-dialog").open) $("#chamado-dialog").showModal();
}

$("#chamados-lista").addEventListener("click", (e) => {
  const linha = e.target.closest("tr[data-id]");
  if (linha) abrirChamado(linha.dataset.id).catch((erro) => mostrar(erro.message));
});
$("#chamados-filtros").addEventListener("submit", (e) => { e.preventDefault(); recarregar(); });
$("#chamado-fechar").addEventListener("click", () => $("#chamado-dialog").close());
$("#chamado-edicao").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const f = e.target.elements;
    await api(`/v1/admin/chamados/${chamadoAtual}`, { method: "PATCH", body: JSON.stringify({ status: f.status.value, prioridade: f.prioridade.value }) });
    await abrirChamado(chamadoAtual);
    recarregar();
  } catch (erro) { mostrar(erro.message); }
});
$("#chamado-resposta").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const f = e.target.elements;
    await api(`/v1/admin/chamados/${chamadoAtual}/respostas`, { method: "POST", body: JSON.stringify({ mensagem: f.mensagem.value, interna: f.interna.checked }) });
    e.target.reset();
    await abrirChamado(chamadoAtual);
    recarregar();
  } catch (erro) { mostrar(erro.message); }
});
$("#novo-chamado").addEventListener("click", () => $("#novo-dialog").showModal());
$("#novo-cancelar").addEventListener("click", () => $("#novo-dialog").close());
$("#novo-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const f = Object.fromEntries(new FormData(e.target));
    f.lead_id = Number(f.lead_id);
    await api("/v1/admin/chamados", { method: "POST", body: JSON.stringify(f) });
    e.target.reset();
    $("#novo-dialog").close();
    mostrar("Chamado aberto.", "success");
    recarregar();
  } catch (erro) { mostrar(erro.message); }
});
recarregar();
