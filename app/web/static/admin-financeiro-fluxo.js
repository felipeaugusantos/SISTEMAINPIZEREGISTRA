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

function aviso(texto, tipo = "error") {
  msg.hidden = !texto;
  msg.textContent = texto || "";
  msg.className = `status-message ${tipo}`;
}

// "1.234,56" -> "1234.56"; devolve null quando o texto não é um valor válido.
function lerValor(texto) {
  const limpo = String(texto || "").trim().replace(/\s|R\$/g, "").replace(/\./g, "").replace(",", ".");
  if (limpo === "") return "0";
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
    saldo_inicial: saldo,
    dias: dados.dias,
    agrupamento: dados.agrupamento,
    atraso_dias: dados.atraso_dias,
    reducao_pct: dados.reducao_pct,
    antecipacao_dias: dados.antecipacao_dias,
    aumento_pct: dados.aumento_pct,
  });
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
    <article><span>Saldo de partida</span><strong>${dinheiro(ultimo.saldo_inicial)}</strong><small>Informado por você</small></article>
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

form.addEventListener("submit", (evento) => { evento.preventDefault(); carregar(); });
document.querySelector("#fluxo-cenario").addEventListener("change", () => ultimo && desenharTabela());
carregar();
