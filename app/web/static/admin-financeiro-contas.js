// Contas e saldos: lista as contas com o saldo de hoje e permite criar, editar,
// transferir, ajustar e ver o extrato. O saldo é calculado no servidor.
const msg = document.querySelector("#contas-message");
const moeda = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
const dataFmt = new Intl.DateTimeFormat("pt-BR", { timeZone: "UTC" });
const TIPOS = { corrente: "Conta corrente", poupanca: "Poupança", caixa: "Caixa", investimento: "Investimento", outra: "Outra" };
const BASE = "/v1/admin/financeiro/contas";
let podeGerir = false;
let podeAprovar = false;
let contas = [];
let extratoId = null;

const esc = (valor) => { const s = document.createElement("span"); s.textContent = valor ?? ""; return s.innerHTML; };
const dinheiro = (valor) => moeda.format(Number(valor));
const dia = (iso) => dataFmt.format(new Date(`${iso}T00:00:00Z`));
const isoLocal = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const hoje = () => isoLocal(new Date());

function aviso(texto, tipo = "success") {
  msg.hidden = !texto;
  msg.textContent = texto || "";
  msg.className = `status-message ${tipo}`;
}

async function api(url, opcoes = {}) {
  const resposta = await fetch(url, opcoes);
  const corpo = await resposta.json().catch(() => ({}));
  if (!resposta.ok) {
    const detalhe = Array.isArray(corpo.detail) ? "Revise os valores informados." : corpo.detail;
    throw new Error(detalhe || `Operação não concluída (${resposta.status})`);
  }
  return corpo;
}
const enviar = (url, metodo, corpo) => api(url, { method: metodo, headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo) });

// "1.234,56" -> "1234.56"; "-50,00" vale; null quando o texto não é um valor válido.
function lerValor(texto) {
  const limpo = String(texto || "").trim().replace(/\s|R\$/g, "").replace(/\./g, "").replace(",", ".");
  if (limpo === "") return "";
  return /^-?\d+(\.\d{1,2})?$/.test(limpo) ? limpo : null;
}

document.querySelectorAll("[data-close]").forEach((botao) => botao.addEventListener("click", () => document.getElementById(botao.dataset.close).close()));

function desenhar(dados) {
  contas = dados.itens;
  const total = Number(dados.saldo_total);
  document.querySelector("#contas-metricas").innerHTML = `
    <article class="${total < 0 ? "danger" : ""}"><span>Saldo total</span><strong>${dinheiro(dados.saldo_total)}</strong><small>Soma das contas ativas em ${dia(dados.referencia)}</small></article>
    <article><span>Contas ativas</span><strong>${dados.contas_ativas}</strong><small>${contas.length - dados.contas_ativas} desativada(s)</small></article>`;
  const corpo = document.querySelector("#contas-tbody");
  if (!contas.length) {
    corpo.innerHTML = `<tr><td colspan="6">Nenhuma conta cadastrada.${podeGerir ? " Use “Nova conta” para começar." : ""}</td></tr>`;
    return;
  }
  corpo.innerHTML = contas.map((c) => {
    const acoes = [`<button class="secondary-button" type="button" data-extrato="${c.id}">Extrato</button>`];
    if (podeGerir) acoes.push(`<button class="secondary-button" type="button" data-editar="${c.id}">Editar</button>`);
    if (podeAprovar && c.ativa) acoes.push(`<button class="secondary-button" type="button" data-ajustar="${c.id}">Ajustar saldo</button>`);
    if (podeGerir) acoes.push(`<button class="secondary-button" type="button" data-alternar="${c.id}">${c.ativa ? "Desativar" : "Reativar"}</button>`);
    return `<tr class="${c.ativa ? "" : "inativa"}"><th scope="row">${esc(c.nome)}</th><td>${esc(TIPOS[c.tipo] || c.tipo)}</td><td>${dinheiro(c.saldo_inicial)} em ${dia(c.data_saldo_inicial)}</td><td class="num${Number(c.saldo_atual) < 0 ? " negativo" : ""}">${dinheiro(c.saldo_atual)}</td><td><span class="contas-selo${c.ativa ? "" : " inativa"}">${c.ativa ? "Ativa" : "Desativada"}</span></td><td><div class="contas-acoes">${acoes.join("")}</div></td></tr>`;
  }).join("");
}

async function carregar() {
  try {
    desenhar(await api(BASE));
  } catch (erro) {
    document.querySelector("#contas-tbody").innerHTML = `<tr><td colspan="6">${esc(erro.message)}</td></tr>`;
  }
}

// ---- Nova conta / editar ----
const dlgConta = document.querySelector("#conta-dialog");
const formConta = document.querySelector("#conta-form");
function abrirConta(conta) {
  formConta.reset();
  const nova = !conta;
  formConta.querySelectorAll("[data-so-nova]").forEach((el) => { el.hidden = !nova; });
  formConta.elements.data_saldo_inicial.required = nova;
  formConta.elements.data_saldo_inicial.value = nova ? hoje() : "";
  formConta.elements.id.value = conta ? conta.id : "";
  if (conta) { formConta.elements.nome.value = conta.nome; formConta.elements.tipo.value = conta.tipo; }
  document.querySelector("#conta-titulo").textContent = nova ? "Nova conta" : "Editar conta";
  dlgConta.showModal();
}
formConta.addEventListener("submit", async (e) => {
  e.preventDefault();
  const d = Object.fromEntries(new FormData(formConta));
  try {
    if (d.id) {
      await enviar(`${BASE}/${d.id}`, "PATCH", { nome: d.nome.trim(), tipo: d.tipo });
      aviso("Conta atualizada.");
    } else {
      const saldo = lerValor(d.saldo_inicial);
      if (saldo === null) throw new Error("Informe o saldo no formato 1.234,56 (até duas casas decimais).");
      await enviar(BASE, "POST", { nome: d.nome.trim(), tipo: d.tipo, saldo_inicial: saldo || "0", data_saldo_inicial: d.data_saldo_inicial });
      aviso("Conta criada.");
    }
    dlgConta.close();
    await carregar();
  } catch (erro) { aviso(erro.message, "error"); dlgConta.close(); }
});

// ---- Transferência ----
const dlgTransf = document.querySelector("#transferencia-dialog");
const formTransf = document.querySelector("#transferencia-form");
function abrirTransferencia() {
  const ativas = contas.filter((c) => c.ativa);
  if (ativas.length < 2) { aviso("Cadastre pelo menos duas contas ativas para transferir.", "error"); return; }
  formTransf.reset();
  const opcoes = ativas.map((c) => `<option value="${c.id}">${esc(c.nome)} (${dinheiro(c.saldo_atual)})</option>`).join("");
  formTransf.elements.origem_id.innerHTML = opcoes;
  formTransf.elements.destino_id.innerHTML = opcoes;
  formTransf.elements.destino_id.selectedIndex = 1;
  formTransf.elements.data.value = hoje();
  dlgTransf.showModal();
}
formTransf.addEventListener("submit", async (e) => {
  e.preventDefault();
  const d = Object.fromEntries(new FormData(formTransf));
  try {
    const valor = lerValor(d.valor);
    if (!valor || Number(valor) <= 0) throw new Error("Informe um valor maior que zero, como 1.234,56.");
    await enviar(`${BASE}/transferencias`, "POST", { origem_id: Number(d.origem_id), destino_id: Number(d.destino_id), valor, data: d.data, descricao: d.descricao.trim() || null });
    dlgTransf.close();
    aviso("Transferência registrada.");
    await carregar();
  } catch (erro) { aviso(erro.message, "error"); dlgTransf.close(); }
});

// ---- Ajuste de saldo ----
const dlgAjuste = document.querySelector("#ajuste-dialog");
const formAjuste = document.querySelector("#ajuste-form");
function abrirAjuste(conta) {
  formAjuste.reset();
  formAjuste.elements.id.value = conta.id;
  formAjuste.elements.data.value = hoje();
  document.querySelector("#ajuste-titulo").textContent = `Ajustar saldo — ${conta.nome}`;
  dlgAjuste.showModal();
}
formAjuste.addEventListener("submit", async (e) => {
  e.preventDefault();
  const d = Object.fromEntries(new FormData(formAjuste));
  try {
    const valor = lerValor(d.valor);
    if (!valor || Number(valor) === 0) throw new Error("Informe o valor do ajuste, diferente de zero, como -50,00.");
    await enviar(`${BASE}/${d.id}/ajustes`, "POST", { valor, data: d.data, motivo: d.motivo.trim() });
    dlgAjuste.close();
    aviso("Ajuste registrado.");
    await carregar();
  } catch (erro) { aviso(erro.message, "error"); dlgAjuste.close(); }
});

// ---- Extrato ----
const dlgExtrato = document.querySelector("#extrato-dialog");
const formExtrato = document.querySelector("#extrato-form");
let extratoSeq = 0;
async function carregarExtrato() {
  const seq = ++extratoSeq;
  const d = Object.fromEntries(new FormData(formExtrato));
  const corpo = document.querySelector("#extrato-tbody");
  const resumo = document.querySelector("#extrato-resumo");
  if (!d.inicio || !d.fim) { resumo.textContent = "Informe as datas inicial e final."; return; }
  resumo.textContent = "Consultando...";
  try {
    const r = await api(`${BASE}/${extratoId}/extrato?${new URLSearchParams({ inicio: d.inicio, fim: d.fim })}`);
    if (seq !== extratoSeq) return;  // resposta de uma consulta antiga
    document.querySelector("#extrato-titulo").textContent = `Extrato — ${r.conta.nome}`;
    resumo.textContent = `Saldo anterior ${dinheiro(r.saldo_anterior)} · entradas ${dinheiro(r.totais.entradas)} · saídas ${dinheiro(r.totais.saidas)} · saldo final ${dinheiro(r.totais.saldo_final)}`;
    corpo.innerHTML = r.itens.length
      ? r.itens.map((i) => `<tr><td>${dia(i.data)}</td><td>${esc(i.descricao)}</td><td class="num${Number(i.valor) < 0 ? " negativo" : ""}">${dinheiro(i.valor)}</td><td class="num">${dinheiro(i.saldo_apos)}</td></tr>`).join("")
      : '<tr><td colspan="4">Nenhum lançamento neste período.</td></tr>';
  } catch (erro) {
    if (seq !== extratoSeq) return;
    resumo.textContent = erro.message;
    corpo.innerHTML = '<tr><td colspan="4">Não foi possível consultar o extrato.</td></tr>';
  }
}
function abrirExtrato(conta) {
  extratoId = conta.id;
  const fim = new Date();
  const inicio = new Date(fim.getTime() - 30 * 86400000);
  formExtrato.elements.inicio.value = isoLocal(inicio);
  formExtrato.elements.fim.value = isoLocal(fim);
  document.querySelector("#extrato-titulo").textContent = `Extrato — ${conta.nome}`;
  dlgExtrato.showModal();
  carregarExtrato();
}
formExtrato.addEventListener("submit", (e) => { e.preventDefault(); carregarExtrato(); });

// ---- Ações da tabela ----
document.querySelector("#contas-tbody").addEventListener("click", async (e) => {
  const alvo = e.target.closest("button");
  if (!alvo) return;
  const achar = (id) => contas.find((c) => String(c.id) === String(id));
  if (alvo.dataset.extrato) abrirExtrato(achar(alvo.dataset.extrato));
  else if (alvo.dataset.editar) abrirConta(achar(alvo.dataset.editar));
  else if (alvo.dataset.ajustar) abrirAjuste(achar(alvo.dataset.ajustar));
  else if (alvo.dataset.alternar) {
    const conta = achar(alvo.dataset.alternar);
    try {
      await enviar(`${BASE}/${conta.id}`, "PATCH", { ativa: !conta.ativa });
      aviso(conta.ativa ? "Conta desativada. Ela sai do saldo total e não aceita novas baixas." : "Conta reativada.");
      await carregar();
    } catch (erro) { aviso(erro.message, "error"); }
  }
});
document.querySelector("#nova-conta").addEventListener("click", () => abrirConta(null));
document.querySelector("#transferir").addEventListener("click", abrirTransferencia);

api("/v1/auth/me")
  .then((usuario) => {
    const permissoes = usuario.permissoes || [];
    const admin = usuario.superadmin || usuario.perfil === "administrador";
    podeGerir = admin || permissoes.includes("finance.manage");
    podeAprovar = admin || permissoes.includes("finance.approve");
    document.querySelector("#nova-conta").hidden = !podeGerir;
    document.querySelector("#transferir").hidden = !podeGerir;
    if (!podeGerir) aviso("Você tem acesso somente leitura às contas. Peça a um perfil com finance.manage para alterá-las.", "loading");
    return carregar();
  })
  .catch((erro) => aviso(erro.message, "error"));
