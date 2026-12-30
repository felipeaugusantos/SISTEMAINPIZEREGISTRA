// Fluxo de caixa projetado: consulta /v1/admin/financeiro/fluxo-caixa e desenha o
// gráfico (SVG, sem biblioteca) e a tabela por período dos três cenários.
const msg = document.querySelector("#fluxo-message");
const form = document.querySelector("#fluxo-form");
const moeda = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
const dataCurta = new Intl.DateTimeFormat("pt-BR", { day: "2-digit", month: "2-digit", timeZone: "UTC" });
const NOMES = { base: "Base", conservador: "Conservador", otimista: "Otimista" };
// Cor e traço mudam juntos: o gráfico não depende só da cor para distinguir as linhas.
const ESTILOS = {
  base: { cor: "#1f6f4a", traco: "" },
  conservador: { cor: "#a02a20", traco: "7 4" },
  otimista: { cor: "#1d5fa3", traco: "2 4" },
};
let ultimo = null;

const esc = (valor) => { const s = document.createElement("span"); s.textContent = valor ?? ""; return s.innerHTML; };
const dinheiro = (valor) => moeda.format(Number(valor));
const dia = (iso) => dataCurta.format(new Date(`${iso}T00:00:00Z`));
const periodo = (p) => (p.inicio === p.fim ? dia(p.inicio) : `${dia(p.inicio)} a ${dia(p.fim)}`);

// De onde veio o saldo de partida. Resposta sem o campo (versão antiga) conta como informado.
function origemSaldo(r) {
  if (r.saldo_origem !== "contas") return "Informado por você";
  const n = Number(r.contas_consideradas) || 0;
  return `Soma de ${n} conta${n === 1 ? "" : "s"} cadastrada${n === 1 ? "" : "s"}`;
}

function aviso(texto, tipo = "error") {
  msg.hidden = !texto;
  msg.textContent = texto || "";
  msg.className = `status-message ${tipo}`;
}

// "1.234,56" -> "1234.56"; devolve null quando o texto não é um valor válido.
function lerValor(texto) {
  const limpo = String(texto || "").trim().replace(/\s|R\$/g, "").replace(/\./g, "").replace(",", ".");
  if (limpo === "") return "";  // em branco: o servidor usa o saldo das contas cadastradas
  return /^-?\d+(\.\d{1,2})?$/.test(limpo) ? limpo : null;
}

async function carregar() {
  const dados = Object.fromEntries(new FormData(form));
  const saldo = lerValor(dados.saldo_inicial);
  if (saldo === null) {
    aviso("Informe o saldo no formato 1.234,56 (até duas casas decimais).");
    return;
  }
  const parametros = new URLSearchParams({
    dias: dados.dias,
    agrupamento: dados.agrupamento,
    atraso_dias: dados.atraso_dias,
    reducao_pct: dados.reducao_pct,
    antecipacao_dias: dados.antecipacao_dias,
    aumento_pct: dados.aumento_pct,
  });
  if (saldo !== "") parametros.set("saldo_inicial", saldo);
  aviso("Calculando a projeção...", "info");
  try {
    const resposta = await fetch(`/v1/admin/financeiro/fluxo-caixa?${parametros}`);
    const corpo = await resposta.json().catch(() => ({}));
    if (!resposta.ok) {
      const detalhe = Array.isArray(corpo.detail) ? "Revise os valores informados." : corpo.detail;
      throw new Error(detalhe || "Não foi possível calcular a projeção.");
    }
    ultimo = corpo;
    aviso("");
    desenhar();
  } catch (erro) {
    aviso(erro.message || "Não foi possível calcular a projeção.");
  }
}

function desenhar() {
  const base = ultimo.cenarios.base;
  const totais = base.totais;
  const menor = base.menor_saldo;
  const negativo = Number(menor.valor) < 0;
  document.querySelector("#fluxo-metricas").innerHTML = `
    <article><span>Saldo de partida</span><strong>${dinheiro(ultimo.saldo_inicial)}</strong><small>${origemSaldo(ultimo)}</small></article>
    <article class="receivable"><span>A receber na janela</span><strong>${dinheiro(totais.entradas)}</strong><small>Próximos ${ultimo.dias} dias</small></article>
    <article class="payable"><span>A pagar na janela</span><strong>${dinheiro(totais.saidas)}</strong><small>Próximos ${ultimo.dias} dias</small></article>
    <article><span>Saldo em ${dia(ultimo.fim)}</span><strong>${dinheiro(totais.saldo_final)}</strong><small>Cenário base</small></article>
    <article class="${negativo ? "danger" : ""}"><span>Menor saldo</span><strong>${dinheiro(menor.valor)}</strong><small>${negativo ? "Negativo em " : "Em "}${esc(periodo(menor))}</small></article>`;

  const alertas = [];
  for (const nome of ["base", "conservador", "otimista"]) {
    const primeiro = ultimo.cenarios[nome].primeiro_saldo_negativo;
    if (primeiro) {
      alertas.push(`<p class="fluxo-alerta"><strong>Cenário ${NOMES[nome].toLowerCase()}:</strong> o saldo fica negativo (${dinheiro(primeiro.valor)}) no período de ${esc(periodo(primeiro))}.</p>`);
    }
  }
  const vencidas = ultimo.vencidas;
  const totalVencidas = vencidas.receber.quantidade + vencidas.pagar.quantidade;
  if (totalVencidas) {
    alertas.push(`<p class="fluxo-alerta aviso">${vencidas.receber.quantidade} parcela(s) a receber (${dinheiro(vencidas.receber.valor)}) e ${vencidas.pagar.quantidade} a pagar (${dinheiro(vencidas.pagar.valor)}) já venceram e entram na projeção em ${dia(ultimo.referencia)}.</p>`);
  }
  document.querySelector("#fluxo-alertas").innerHTML = alertas.join("");

  desenharGrafico();
  desenharTabela();
}

function desenharGrafico() {
  const nomes = Object.keys(ESTILOS);
  const series = nomes.map((nome) => ultimo.cenarios[nome].periodos.map((p) => Number(p.saldo_final)));
  const inicial = Number(ultimo.saldo_inicial);
  const todos = series.flat().concat(inicial);
  // O zero só entra na escala quando algum saldo fica negativo; do contrário as linhas
  // ficariam achatadas no topo do gráfico.
  if (Math.min(...todos) < 0) todos.push(0);
  let minimo = Math.min(...todos);
  let maximo = Math.max(...todos);
  if (minimo === maximo) { minimo -= 1; maximo += 1; }
  const margem = (maximo - minimo) * 0.08;
  minimo -= margem; maximo += margem;

  const L = 880, A = 320, esq = 96, dir = 16, topo = 14, baixo = 34;
  const quantidade = ultimo.cenarios.base.periodos.length;
  const x = (i) => esq + (quantidade === 1 ? (L - esq - dir) / 2 : (i * (L - esq - dir)) / (quantidade - 1));
  const y = (v) => topo + ((maximo - v) * (A - topo - baixo)) / (maximo - minimo);

  const ticks = [minimo + margem, maximo - margem];
  if (minimo + margem < 0 && maximo - margem > 0) ticks.push(0);
  const grade = ticks.map((v) => `<line class="${v === 0 ? "zero" : "eixo"}" x1="${esq}" x2="${L - dir}" y1="${y(v)}" y2="${y(v)}"/><text x="${esq - 8}" y="${y(v) + 4}" text-anchor="end">${esc(moeda.format(v))}</text>`).join("");
  const periodos = ultimo.cenarios.base.periodos;
  const rotulos = [0, Math.floor((quantidade - 1) / 2), quantidade - 1]
    .filter((v, i, a) => a.indexOf(v) === i)
    .map((i) => `<text x="${x(i)}" y="${A - 10}" text-anchor="${i === 0 ? "start" : i === quantidade - 1 ? "end" : "middle"}">${dia(periodos[i].inicio)}</text>`).join("");
  const linhas = nomes.map((nome, indice) => {
    const pontos = series[indice].map((v, i) => `${x(i)},${y(v)}`).join(" ");
    const marcas = quantidade <= 31 ? series[indice].map((v, i) => `<circle cx="${x(i)}" cy="${y(v)}" r="3" fill="${ESTILOS[nome].cor}"/>`).join("") : "";
    return `<polyline fill="none" stroke="${ESTILOS[nome].cor}" stroke-width="2.5" ${ESTILOS[nome].traco ? `stroke-dasharray="${ESTILOS[nome].traco}"` : ""} points="${pontos}"/>${marcas}`;
  }).join("");

  const resumo = nomes.map((nome) => `${NOMES[nome]}: saldo final ${dinheiro(ultimo.cenarios[nome].totais.saldo_final)}`).join("; ");
  document.querySelector("#fluxo-grafico").innerHTML = `<svg viewBox="0 0 ${L} ${A}" role="img" aria-labelledby="fluxo-grafico-titulo"><title id="fluxo-grafico-titulo">Saldo projetado até ${dia(ultimo.fim)}. ${esc(resumo)}.</title>${grade}${rotulos}${linhas}</svg>`;
  document.querySelector("#fluxo-grafico-descricao").textContent = `Saldo projetado de ${dia(ultimo.referencia)} a ${dia(ultimo.fim)}, por ${{ dia: "dia", semana: "semana", mes: "mês" }[ultimo.agrupamento]}. ${minimo < 0 ? " A linha pontilhada marca o zero." : ""}`;
  document.querySelector("#fluxo-legenda").innerHTML = nomes.map((nome) => `<li><svg viewBox="0 0 34 10" aria-hidden="true"><line x1="1" x2="33" y1="5" y2="5" stroke="${ESTILOS[nome].cor}" stroke-width="2.5" ${ESTILOS[nome].traco ? `stroke-dasharray="${ESTILOS[nome].traco}"` : ""}/></svg>${NOMES[nome]}: ${dinheiro(ultimo.cenarios[nome].totais.saldo_final)} ao final</li>`).join("");
}

function desenharTabela() {
  const nome = document.querySelector("#fluxo-cenario").value;
  const cenario = ultimo.cenarios[nome];
  document.querySelector("#fluxo-caption").textContent = `Cenário ${NOMES[nome].toLowerCase()}: ${ultimo.dias} dias a partir de ${dia(ultimo.referencia)}.`;
  const linhas = cenario.periodos.map((p) => `<tr><th scope="row">${esc(periodo(p))}</th><td class="num">${dinheiro(p.entradas)}</td><td class="num">${dinheiro(p.saidas)}</td><td class="num">${dinheiro(p.liquido)}</td><td class="num${p.negativo ? " negativo" : ""}">${dinheiro(p.saldo_final)}${p.negativo ? ` (chegou a ${dinheiro(p.saldo_minimo)})` : ""}</td></tr>`).join("");
  const t = cenario.totais;
  document.querySelector("#fluxo-tbody").innerHTML = `${linhas}<tr><th scope="row">Total</th><td class="num">${dinheiro(t.entradas)}</td><td class="num">${dinheiro(t.saidas)}</td><td class="num">${dinheiro(t.liquido)}</td><td class="num">${dinheiro(t.saldo_final)}</td></tr>`;
}

// ---- Fluxo realizado: o que já foi baixado, na data da baixa ----
const formRealizado = document.querySelector("#realizado-form");
const msgRealizado = document.querySelector("#realizado-message");
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const COR_ENTRADA = "#1f6f4a";
const COR_SAIDA = "#a02a20";
const COR_PREVISTO = "#1d5fa3";

function avisoRealizado(texto, tipo = "error") {
  msgRealizado.hidden = !texto;
  msgRealizado.textContent = texto || "";
  msgRealizado.className = `status-message ${tipo}`;
}

async function carregarRealizado() {
  const dados = Object.fromEntries(new FormData(formRealizado));
  const saldo = lerValor(dados.saldo_inicial);
  if (saldo === null) { avisoRealizado("Informe o saldo no formato 1.234,56 (até duas casas decimais)."); return; }
  if (!dados.inicio || !dados.fim) { avisoRealizado("Informe as datas inicial e final."); return; }
  avisoRealizado("Consultando o realizado...", "info");
  try {
    const parametros = new URLSearchParams({ inicio: dados.inicio, fim: dados.fim, agrupamento: dados.agrupamento });
    if (saldo !== "") parametros.set("saldo_inicial", saldo);
    const resposta = await fetch(`/v1/admin/financeiro/fluxo-caixa/realizado?${parametros}`);
    const corpo = await resposta.json().catch(() => ({}));
    if (!resposta.ok) throw new Error((Array.isArray(corpo.detail) ? "Revise os valores informados." : corpo.detail) || "Não foi possível consultar o realizado.");
    avisoRealizado("");
    desenharRealizado(corpo);
  } catch (erro) {
    avisoRealizado(erro.message || "Não foi possível consultar o realizado.");
  }
}

function desenharRealizado(r) {
  const t = r.totais;
  const resultado = Number(t.liquido);
  document.querySelector("#realizado-metricas").innerHTML = `
    <article class="receivable"><span>Recebido</span><strong>${dinheiro(t.entradas)}</strong><small>${r.quantidade.receber} baixa(s)</small></article>
    <article class="payable"><span>Pago</span><strong>${dinheiro(t.saidas)}</strong><small>${r.quantidade.pagar} baixa(s)</small></article>
    <article class="${resultado < 0 ? "danger" : ""}"><span>Resultado do período</span><strong>${dinheiro(t.liquido)}</strong><small>${resultado < 0 ? "Pagou mais do que recebeu" : "Recebeu mais do que pagou"}</small></article>
    <article><span>Saldo em ${dia(r.fim)}</span><strong>${dinheiro(t.saldo_final)}</strong><small>Parte de ${dinheiro(r.saldo_inicial)} · ${origemSaldo(r)}${Number(t.outras_variacoes) ? ` · ${dinheiro(t.outras_variacoes)} em ajustes, transferências e saldos iniciais` : ""}</small></article>`;

  const L = 880, A = 300, esq = 96, dir = 16, topo = 14, baixo = 34;
  const n = r.periodos.length;
  const maximo = Math.max(1, ...r.periodos.flatMap((p) => [Number(p.entradas), Number(p.saidas)])) * 1.08;
  const largura = (L - esq - dir) / n;
  const barra = Math.min(34, largura / 2.6);
  const y = (v) => topo + ((maximo - v) * (A - topo - baixo)) / maximo;
  const base = y(0);
  const barras = r.periodos.map((p, i) => {
    const cx = esq + largura * i + largura / 2;
    const e = Number(p.entradas), s = Number(p.saidas);
    return `<rect x="${cx - barra - 1}" y="${y(e)}" width="${barra}" height="${base - y(e)}" fill="${COR_ENTRADA}"/><rect x="${cx + 1}" y="${y(s)}" width="${barra}" height="${base - y(s)}" fill="url(#hachura)" stroke="${COR_SAIDA}" stroke-width="1.5"/>`;
  }).join("");
  const rotulos = [0, Math.floor((n - 1) / 2), n - 1].filter((v, i, a) => a.indexOf(v) === i)
    .map((i) => `<text x="${esq + largura * i + largura / 2}" y="${A - 10}" text-anchor="${n > 1 && i === 0 ? "start" : n > 1 && i === n - 1 ? "end" : "middle"}">${dia(r.periodos[i].inicio)}</text>`).join("");
  const grade = [maximo / 1.08, 0].map((v) => `<line class="eixo" x1="${esq}" x2="${L - dir}" y1="${y(v)}" y2="${y(v)}"/><text x="${esq - 8}" y="${y(v) + 4}" text-anchor="end">${esc(moeda.format(v))}</text>`).join("");
  const resumo = `Recebido ${dinheiro(t.entradas)}; pago ${dinheiro(t.saidas)}`;
  document.querySelector("#realizado-grafico").innerHTML = `<svg viewBox="0 0 ${L} ${A}" role="img" aria-labelledby="realizado-grafico-titulo"><title id="realizado-grafico-titulo">Entradas e saídas realizadas de ${dia(r.inicio)} a ${dia(r.fim)}. ${esc(resumo)}.</title><defs><pattern id="hachura" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="6" height="6" fill="#fff4f2"/><line x1="0" y1="0" x2="0" y2="6" stroke="${COR_SAIDA}" stroke-width="2.5"/></pattern></defs>${grade}${barras}${rotulos}</svg>`;
  document.querySelector("#realizado-legenda").innerHTML = `<li><svg viewBox="0 0 34 10" aria-hidden="true"><rect width="34" height="10" fill="${COR_ENTRADA}"/></svg>Entradas (recebido)</li><li><svg viewBox="0 0 34 10" aria-hidden="true"><rect x="1" y="1" width="32" height="8" fill="url(#hachura)" stroke="${COR_SAIDA}" stroke-width="1.5"/></svg>Saídas (pago)</li>`;

  document.querySelector("#realizado-caption").textContent = `De ${dia(r.inicio)} a ${dia(r.fim)}, por ${{ dia: "dia", semana: "semana", mes: "mês" }[r.agrupamento]}.`;
  const linhas = r.periodos.map((p) => `<tr><th scope="row">${esc(periodo(p))}</th><td class="num">${dinheiro(p.entradas)}</td><td class="num">${dinheiro(p.saidas)}</td><td class="num">${dinheiro(p.liquido)}</td><td class="num${p.negativo ? " negativo" : ""}">${dinheiro(p.saldo_final)}</td></tr>`).join("");
  document.querySelector("#realizado-tbody").innerHTML = `${linhas}<tr><th scope="row">Total</th><td class="num">${dinheiro(t.entradas)}</td><td class="num">${dinheiro(t.saidas)}</td><td class="num">${dinheiro(t.liquido)}</td><td class="num">${dinheiro(t.saldo_final)}</td></tr>`;
}

(() => {
  const hoje = new Date();
  formRealizado.elements.inicio.value = iso(new Date(hoje.getFullYear(), hoje.getMonth(), 1));
  formRealizado.elements.fim.value = iso(hoje);
})();
formRealizado.addEventListener("submit", (evento) => { evento.preventDefault(); carregarRealizado(); });

// ---- Previsto x realizado: vencimentos do período contra o que foi baixado nele ----
const formPr = document.querySelector("#pr-form");
const msgPr = document.querySelector("#pr-message");
let prSeq = 0;

function avisoPr(texto, tipo = "error") {
  msgPr.hidden = !texto;
  msgPr.textContent = texto || "";
  msgPr.className = `status-message ${tipo}`;
}

const pct = (v) => (v === null || v === undefined ? "sem previsto" : `${Number(v).toLocaleString("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}% do previsto`);

async function carregarPr() {
  const seq = ++prSeq;
  const dados = Object.fromEntries(new FormData(formPr));
  if (!dados.inicio || !dados.fim) { avisoPr("Informe as datas inicial e final."); return; }
  avisoPr("Comparando previsto e realizado...", "info");
  try {
    const resposta = await fetch(`/v1/admin/financeiro/fluxo-caixa/previsto-realizado?${new URLSearchParams(dados)}`);
    const corpo = await resposta.json().catch(() => ({}));
    if (!resposta.ok) throw new Error((Array.isArray(corpo.detail) ? "Revise os valores informados." : corpo.detail) || "Não foi possível comparar o período.");
    if (seq !== prSeq) return;  // resposta de uma consulta antiga
    avisoPr("");
    desenharPr(corpo);
  } catch (erro) {
    if (seq === prSeq) avisoPr(erro.message || "Não foi possível comparar o período.");
  }
}

function desenharPr(r) {
  const t = r.totais;
  const dif = Number(t.diferenca);
  const aberto = r.vencido_em_aberto || { receber: { quantidade: 0, valor: "0" }, pagar: { quantidade: 0, valor: "0" } };
  document.querySelector("#pr-metricas").innerHTML = `
    <article class="receivable"><span>Entradas</span><strong>${dinheiro(t.realizado_entradas)}</strong><small>de ${dinheiro(t.previsto_entradas)} previstos · ${pct(t.execucao_entradas_pct)}</small></article>
    <article class="payable"><span>Saídas</span><strong>${dinheiro(t.realizado_saidas)}</strong><small>de ${dinheiro(t.previsto_saidas)} previstos · ${pct(t.execucao_saidas_pct)}</small></article>
    <article class="${dif < 0 ? "danger" : ""}"><span>Diferença no resultado</span><strong>${dinheiro(t.diferenca)}</strong><small>Previsto ${dinheiro(t.resultado_previsto)} · realizado ${dinheiro(t.resultado_realizado)}</small></article>
    <article><span>Vencido e em aberto</span><strong>${dinheiro(Number(aberto.receber.valor) + Number(aberto.pagar.valor))}</strong><small>${aberto.receber.quantidade} a receber (${dinheiro(aberto.receber.valor)}) · ${aberto.pagar.quantidade} a pagar (${dinheiro(aberto.pagar.valor)})</small></article>`;

  const L = 880, A = 300, esq = 96, dir = 16, topo = 14, baixo = 34;
  const n = r.periodos.length;
  const valores = r.periodos.flatMap((p) => [Number(p.resultado_previsto), Number(p.resultado_realizado)]);
  const maximo = Math.max(1, ...valores) * 1.08;
  const minimo = Math.min(0, ...valores) * 1.08;
  const largura = (L - esq - dir) / n;
  const barra = Math.min(34, largura / 2.6);
  const y = (v) => topo + ((maximo - v) * (A - topo - baixo)) / (maximo - minimo);
  const zero = y(0);
  const retangulo = (x, v, atributos) => `<rect x="${x}" y="${Math.min(y(v), zero)}" width="${barra}" height="${Math.max(1, Math.abs(zero - y(v)))}" ${atributos}/>`;
  const barras = r.periodos.map((p, i) => {
    const cx = esq + largura * i + largura / 2;
    return retangulo(cx - barra - 1, Number(p.resultado_previsto), `fill="#fff" stroke="${COR_PREVISTO}" stroke-width="2" stroke-dasharray="4 3"`) + retangulo(cx + 1, Number(p.resultado_realizado), `fill="${COR_ENTRADA}"`);
  }).join("");
  const rotulos = [0, Math.floor((n - 1) / 2), n - 1].filter((v, i, a) => a.indexOf(v) === i)
    .map((i) => `<text x="${esq + largura * i + largura / 2}" y="${A - 10}" text-anchor="${n > 1 && i === 0 ? "start" : n > 1 && i === n - 1 ? "end" : "middle"}">${dia(r.periodos[i].inicio)}</text>`).join("");
  const grade = [...new Set([maximo / 1.08, 0, minimo / 1.08])].map((v) => `<line class="${v === 0 ? "zero" : "eixo"}" x1="${esq}" x2="${L - dir}" y1="${y(v)}" y2="${y(v)}"/><text x="${esq - 8}" y="${y(v) + 4}" text-anchor="end">${esc(moeda.format(v))}</text>`).join("");
  const resumo = `Resultado previsto ${dinheiro(t.resultado_previsto)}; realizado ${dinheiro(t.resultado_realizado)}`;
  document.querySelector("#pr-grafico").innerHTML = `<svg viewBox="0 0 ${L} ${A}" role="img" aria-labelledby="pr-grafico-titulo"><title id="pr-grafico-titulo">Resultado previsto e realizado de ${dia(r.inicio)} a ${dia(r.fim)}. ${esc(resumo)}.</title>${grade}${barras}${rotulos}</svg>`;
  document.querySelector("#pr-legenda").innerHTML = `<li><svg viewBox="0 0 34 10" aria-hidden="true"><rect x="1" y="1" width="32" height="8" fill="#fff" stroke="${COR_PREVISTO}" stroke-width="2" stroke-dasharray="4 3"/></svg>Resultado previsto (vencimentos)</li><li><svg viewBox="0 0 34 10" aria-hidden="true"><rect width="34" height="10" fill="${COR_ENTRADA}"/></svg>Resultado realizado (baixas)</li>`;

  document.querySelector("#pr-caption").textContent = `De ${dia(r.inicio)} a ${dia(r.fim)}, por ${{ dia: "dia", semana: "semana", mes: "mês" }[r.agrupamento]}.`;
  const celulaDif = (v) => `<td class="num${Number(v) < 0 ? " negativo" : Number(v) > 0 ? " positivo" : ""}">${dinheiro(v)}</td>`;
  const linha = (rotulo, p) => `<tr><th scope="row">${rotulo}</th><td class="num">${dinheiro(p.previsto_entradas)}</td><td class="num">${dinheiro(p.realizado_entradas)}</td><td class="num">${dinheiro(p.previsto_saidas)}</td><td class="num">${dinheiro(p.realizado_saidas)}</td>${celulaDif(p.diferenca)}</tr>`;
  document.querySelector("#pr-tbody").innerHTML = r.periodos.map((p) => linha(esc(periodo(p)), p)).join("") + linha("Total", t);
}

(() => {
  const hoje = new Date();
  formPr.elements.inicio.value = iso(new Date(hoje.getFullYear(), hoje.getMonth(), 1));
  formPr.elements.fim.value = iso(hoje);
})();
formPr.addEventListener("submit", (evento) => { evento.preventDefault(); carregarPr(); });

form.addEventListener("submit", (evento) => { evento.preventDefault(); carregar(); });
document.querySelector("#fluxo-cenario").addEventListener("change", () => ultimo && desenharTabela());
carregar();
carregarRealizado();
carregarPr();
