// Navegação única do módulo Financeiro: agrupa as áreas por finalidade e
// marca a página atual. Substitui a barra de abas duplicada em cada HTML
// (o <nav> original continua no HTML como alternativa sem JavaScript).
(() => {
  const grupos = [
    ["Operação", [
      ["/admin/financeiro", "Visão geral", "overview"],
      ["/admin/financeiro/contas-a-receber", "Contas a receber", "receber"],
      ["/admin/financeiro/contas-a-pagar", "Contas a pagar", "pagar"],
      ["/admin/financeiro/contas", "Contas e saldos"],
    ]],
    ["Conciliação e fiscal", [
      ["/admin/financeiro/conciliacao", "Conciliação"],
      ["/admin/financeiro/nfse", "NFS-e"],
      ["/admin/financeiro/retribuicoes", "Retribuições INPI"],
    ]],
    ["Análises", [
      ["/admin/financeiro/fluxo-de-caixa", "Fluxo de caixa"],
      ["/admin/financeiro/plano-contas", "Plano de contas e DRE"],
      ["/admin/financeiro/lucratividade", "Lucratividade"],
      ["/admin/financeiro/comissoes", "Comissões"],
    ]],
    ["Cadastros", [
      ["/admin/financeiro/categorias", "Categorias"],
      ["/admin/financeiro/formas-pagamento", "Formas de pagamento"],
      ["/admin/financeiro/configuracao-propostas", "Padrões de propostas"],
    ]],
  ];
  const nav = document.querySelector("nav.finance-tabs");
  if (!nav) return;
  const atual = location.pathname.replace(/\/+$/, "") || "/";
  const esc = (t) => { const s = document.createElement("span"); s.textContent = t; return s.innerHTML; };
  nav.classList.add("finance-nav");
  nav.innerHTML = grupos.map(([titulo, links]) => `
    <div class="finance-nav-group" role="group" aria-label="${esc(titulo)}">
      <span class="finance-nav-title">${esc(titulo)}</span>
      <div class="finance-nav-links">${links.map(([href, texto, tab]) => {
        const ativo = href === atual;
        return `<a href="${href}"${tab ? ` data-finance-tab="${tab}"` : ""}${ativo ? ' class="active" aria-current="page"' : ""}>${esc(texto)}</a>`;
      }).join("")}</div>
    </div>`).join("");
})();
