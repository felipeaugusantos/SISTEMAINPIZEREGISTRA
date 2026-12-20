const fila = document.querySelector("#meu-dia-fila");
const mensagem = document.querySelector("#meu-dia-mensagem");
const escopo = document.querySelector("#meu-dia-escopo");
const TITULOS = { atrasados: "Atrasados", hoje: "Para hoje", parados: "Parados" };
const quando = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" });
let carga = 0;

function esc(valor) {
  return String(valor ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}
function avisar(texto, tipo = "error") {
  mensagem.hidden = !texto;
  mensagem.textContent = texto;
  mensagem.className = `status-message ${tipo}`;
}
async function api(url, opcoes = {}) {
  const resposta = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opcoes });
  const dados = await resposta.json().catch(() => ({}));
  if (!resposta.ok) throw new Error(typeof dados.detail === "string" ? dados.detail : `Não foi possível concluir (${resposta.status})`);
  return dados;
}
function linha(item, podeConcluir) {
  const concluir = podeConcluir && item.lembretes.length
    ? `<button type="button" class="secondary-button meu-dia-concluir" data-ids="${item.lembretes.join(",")}">Concluir lembrete${item.lembretes.length > 1 ? "s" : ""}</button>`
    : "";
  return `<li class="meu-dia-item"><div><strong>${esc(item.nome)}</strong>
    <small>${esc([item.empresa, item.marca, item.etapa, item.responsavel || "Sem responsável"].filter(Boolean).join(" · "))}</small>
    <ul class="meu-dia-motivos">${item.motivos.map(motivo => `<li>${esc(motivo)}</li>`).join("")}</ul>
    ${item.prazo ? `<small>Prazo: ${quando.format(new Date(item.prazo))}</small>` : ""}</div>
    <div class="meu-dia-acoes">${concluir}<a class="primary-button" href="/admin/pesquisas?lead_id=${Number(item.lead_id)}">Abrir</a></div></li>`;
}
function desenhar(dados) {
  const blocos = Object.entries(TITULOS)
    .filter(([grupo]) => dados.totais[grupo])
    .map(([grupo, titulo]) => {
      const itens = dados.grupos[grupo];
      const resto = dados.totais[grupo] - itens.length;
      return `<section class="meu-dia-grupo ${grupo}"><h2>${titulo} (${dados.totais[grupo]})</h2>
        <ul class="meu-dia-lista">${itens.map(item => linha(item, dados.acoes.concluir_lembretes)).join("")}</ul>
        ${resto > 0 ? `<p class="meu-dia-vazio">Mais ${resto} depois destes. Resolva os primeiros para ver o restante.</p>` : ""}</section>`;
    });
  fila.innerHTML = blocos.join("") || `<p class="meu-dia-vazio">Nada pendente por aqui. Troque o filtro "Mostrar" para ver outras filas.</p>`;
}
async function carregar() {
  const atual = ++carga;
  try {
    const dados = await api(`/v1/admin/meu-dia?escopo=${encodeURIComponent(escopo.value)}`);
    if (atual === carga) desenhar(dados);
  } catch (erro) {
    if (atual === carga) avisar(erro.message);
  }
}
fila.addEventListener("click", async evento => {
  const botao = evento.target.closest(".meu-dia-concluir");
  if (!botao) return;
  const ids = botao.dataset.ids.split(",").map(Number);
  if (!window.confirm(`Concluir ${ids.length} lembrete(s)? Só confirme se a tarefa já foi feita.`)) return;
  botao.disabled = true;
  try {
    await api("/v1/admin/crm/lembretes/concluir-em-lote", { method: "POST", body: JSON.stringify({ ids }) });
    avisar("Lembrete concluído.", "success");
    await carregar();
  } catch (erro) {
    botao.disabled = false;
    avisar(erro.message);
  }
});
escopo.addEventListener("change", () => { avisar(""); carregar(); });
document.querySelector("#meu-dia-atualizar").addEventListener("click", () => { avisar(""); carregar(); });
carregar();
