const adminSections = [
  { id: "overview", label: "Visão geral", href: "/admin", symbol: "VG", permission: "dashboard.view" },
  { id: "updates", label: "Atualizações", href: "/admin/atualizacoes", symbol: "AT", permission: "dashboard.view" },
  { id: "reports", label: "Relatórios", href: "/admin/relatorios", symbol: "RE", permissions: ["leads.view", "crm.view", "finance.view", "legal.view", "portfolio.view"] },
  { id: "comercial", label: "Comercial", href: "/admin/consulta", symbol: "CO", permission: "leads.view" },
  { id: "consulta", label: "Consulta de marcas", href: "/admin/consulta", symbol: "CM", permission: "leads.view", parent: "comercial" },
  { id: "figurativa", label: "Busca figurativa", href: "/admin/figurativa", symbol: "BF", permission: "leads.view", parent: "comercial" },
  { id: "leads", label: "Leads, pesquisas e análises", href: "/admin/pesquisas", symbol: "AN", permission: "leads.view", parent: "comercial" },
  { id: "crm", label: "CRM", href: "/admin/crm", symbol: "CR", permission: "crm.view", parent: "comercial" },
  { id: "assistente", label: "Zezinho das Marcas", href: "/admin/assistente", symbol: "IA", permission: "*", parent: "comercial" },
  { id: "prospeccao", label: "Radar de Prospecção", href: "/admin/prospeccao", symbol: "RP", permission: "prospeccao.view", parent: "comercial" },
  { id: "finance", label: "Financeiro", href: "/admin/financeiro", symbol: "FI", permission: "finance.view" },
  { id: "finance-payable", label: "Contas a pagar", href: "/admin/financeiro/contas-a-pagar", symbol: "CP", permission: "finance.view", parent: "finance" },
  { id: "finance-receivable", label: "Contas a receber", href: "/admin/financeiro/contas-a-receber", symbol: "CR", permission: "finance.view", parent: "finance" },
  { id: "finance-categorias", label: "Categorias", href: "/admin/financeiro/categorias", symbol: "CT", permission: "finance.view", parent: "finance" },
  { id: "finance-payment-methods", label: "Formas de pagamento", href: "/admin/financeiro/formas-pagamento", symbol: "FP", permission: "finance.view", parent: "finance" },
  { id: "finance-retribuicoes", label: "Retribuições INPI", href: "/admin/financeiro/retribuicoes", symbol: "RI", permission: "finance.view", parent: "finance" },
  { id: "finance-plano-contas", label: "Plano de contas & DRE", href: "/admin/financeiro/plano-contas", symbol: "PC", permission: "finance.view", parent: "finance" },
  { id: "finance-proposta-planos", label: "Padrões contábeis de propostas", href: "/admin/financeiro/configuracao-propostas", symbol: "PP", permission: "finance.manage", parent: "finance" },
  { id: "finance-lucratividade", label: "Lucratividade", href: "/admin/financeiro/lucratividade", symbol: "LU", permission: "finance.view", parent: "finance" },
  { id: "finance-comissoes", label: "Comissões", href: "/admin/financeiro/comissoes", symbol: "CS", permission: "finance.view", parent: "finance" },
  { id: "finance-conciliacao", label: "Conciliação bancária", href: "/admin/financeiro/conciliacao", symbol: "CB", permission: "finance.view", parent: "finance" },
  { id: "finance-nfse", label: "NFS-e", href: "/admin/financeiro/nfse", symbol: "NF", permission: "finance.view", parent: "finance" },
  { id: "juridico", label: "Jurídico", href: "/admin/processos-monitorados", symbol: "JU", permission: "portfolio.view" },
  { id: "portfolio", label: "Processos monitorados", href: "/admin/processos-monitorados", symbol: "PM", permission: "portfolio.view", parent: "juridico" },
  { id: "legal", label: "Operação jurídica", href: "/admin/operacao-juridica", symbol: "OJ", permission: "legal.view", parent: "juridico" },
  { id: "production", label: "Produção e auditoria", href: "/admin/producao", symbol: "PR", permission: "production.view" },
  { id: "finance-log", label: "Log Financeiro", href: "/admin/producao/log-financeiro", symbol: "LF", permission: "finance.view", parent: "production", profiles: ["administrador", "tech", "ceo", "financeiro"] },
  { id: "configuracao", label: "Configuração", href: "/admin/configuracao/regras-automaticas", symbol: "CG", permission: "leads.view" },
  { id: "reliability", label: "Confiabilidade e LGPD", href: "/admin/confiabilidade", symbol: "CF", permission: "production.manage", parent: "configuracao" },
  { id: "observability", label: "Observabilidade", href: "/admin/observabilidade", symbol: "OB", permission: "production.view", profiles: ["administrador", "tech"], parent: "configuracao" },
  { id: "monitoramento", label: "Monitoramento de uso", href: "/admin/monitoramento", symbol: "MU", permission: "production.view", profiles: ["administrador", "tech"], parent: "configuracao" },
  { id: "config-regras", label: "Regras automáticas", href: "/admin/configuracao/regras-automaticas", symbol: "RA", permission: "leads.view", parent: "configuracao" },
  { id: "config-propostas", label: "Modelo de propostas", href: "/admin/configuracao/modelo-propostas", symbol: "PR", permission: "leads.view", parent: "configuracao" },
  { id: "config-email-leads", label: "Modelo de e-mail (leads)", href: "/admin/configuracao/modelo-email-leads", symbol: "EM", permission: "leads.view", parent: "configuracao" },
  { id: "config-script-atendimento", label: "Script de atendimento", href: "/admin/configuracao/script-atendimento", symbol: "SC", permission: "leads.view", parent: "configuracao" },
  { id: "config-rpi", label: "Consulta RPI", href: "/admin/configuracao/consulta-rpi?v=7", symbol: "RPI", permission: "rpi.view", parent: "configuracao" },
  { id: "config-whatsapp", label: "WhatsApp e consentimentos", href: "/admin/configuracao/whatsapp", symbol: "WA", permission: "leads.view", parent: "configuracao" },
  { id: "config-clicksign", label: "Clicksign", href: "/admin/configuracao/clicksign", symbol: "CS", permission: "production.view", parent: "configuracao" },
  { id: "config-onboarding", label: "Onboarding SaaS", href: "/admin/configuracao/onboarding", symbol: "ON", permission: "dashboard.view", parent: "configuracao", superadmin: true },
  { id: "config-feature-flags", label: "Feature flags", href: "/admin/feature-flags", symbol: "FF", permission: "dashboard.view", parent: "configuracao", superadmin: true },
  { id: "users", label: "Usuários e acessos", href: "/admin/usuarios", symbol: "UA", permission: "users.view", parent: "configuracao" },
  { id: "saas", label: "Empresas e planos", href: "/admin/saas", symbol: "SA", superadmin: true },
];

// Ícones dos itens de nível superior do menu (achado do usuário: a
// abreviação de 2 letras é difícil de reconhecer de relance com o menu
// recolhido -- só os itens de nível superior ficam visíveis nesse estado,
// os de submenu somem por completo). Mesmo estilo já usado no ícone do
// botão de recolher (viewBox 0 0 24 24, stroke=currentColor). Itens sem
// entrada aqui (submenus) continuam com a abreviação de texto.
const ADMIN_NAV_ICONS = {
  overview: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  updates: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>',
  reports: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2Z"/><path d="M8 7h8M8 11h8M8 15h5"/>',
  comercial: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1" fill="currentColor"/>',
  finance: '<rect x="1" y="4" width="22" height="16" rx="2"/><line x1="1" y1="10" x2="23" y2="10"/>',
  juridico: '<rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>',
  production: '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
  configuracao: '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>',
  saas: '<rect x="4" y="3" width="16" height="18" rx="1"/><rect x="8" y="7" width="2" height="2"/><rect x="14" y="7" width="2" height="2"/><rect x="8" y="12" width="2" height="2"/><rect x="14" y="12" width="2" height="2"/><rect x="10" y="17" width="4" height="4"/>',
};

function navSymbolMarkup(section) {
  const icone = ADMIN_NAV_ICONS[section.id];
  if (!icone) return section.symbol;
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icone}</svg>`;
}

function readCookie(name) { return decodeURIComponent(document.cookie.split("; ").find(x => x.startsWith(`${name}=`))?.split("=").slice(1).join("=") || ""); }
const originalFetch = window.fetch.bind(window);

// Uma consulta por página: o cabeçalho e os módulos podem compartilhar
// o resultado. Se falhar, uma nova tentativa volta ao servidor.
let consultaSessaoAdmin = null;
window.ZRAdminSession = {
  load() {
    if (!consultaSessaoAdmin) {
      consultaSessaoAdmin = (async () => {
        const resposta = await originalFetch("/v1/auth/me");
        if (!resposta.ok) {
          const dados = await resposta.json().catch(() => null);
          const erro = new Error("Não foi possível consultar a sessão.");
          erro.status = resposta.status;
          erro.detail = dados?.detail;
          throw erro;
        }
        const usuario = await resposta.json();
        if (typeof usuario?.nome !== "string" || typeof usuario?.perfil !== "string") {
          throw new Error("Resposta da sessão inválida.");
        }
        return usuario;
      })().then(usuario => {
        aplicarSessaoAdmin(usuario);
        return usuario;
      }).catch(erro => {
        consultaSessaoAdmin = null;
        mostrarFalhaSessaoAdmin(erro);
        throw erro;
      });
    }
    return consultaSessaoAdmin;
  },
};
window.fetch = async (input, init = {}) => {
  const method = (init.method || "GET").toUpperCase();
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) init.headers = { ...(init.headers || {}), "X-CSRF-Token": readCookie("zr_csrf") };
  let response = await originalFetch(input, init);
  if (response.status === 401) { location.href = "/login"; return response; }
  if (response.status === 403 && !["GET", "HEAD", "OPTIONS"].includes(method)) {
    const error = await response.clone().json().catch(() => ({}));
    if (String(error.detail || "").toLowerCase().includes("csrf")) {
      const renewal = await originalFetch("/v1/auth/csrf");
      if (renewal.ok) {
        const { csrf_token: token } = await renewal.json();
        init.headers = { ...(init.headers || {}), "X-CSRF-Token": token };
        response = await originalFetch(input, init);
      }
    }
  }
  return response;
};

// Fase 19.1 (white-label): outros escritórios usam o sistema, cada um com
// a sua marca. Nome, logo e cor vêm da organização do usuário logado
// (/v1/auth/me -> organizacao.marca); a organização padrão sem nada
// configurado ("propria" falso) mantém a identidade de sempre.
const NOME_PLATAFORMA = "Zé Registra";
// Arte original única na barra lateral, cabeçalho móvel e assistente flutuante.
const ADMIN_CHARACTER_URL = "/static/assets/personagem.png?v=1";
function aplicarMarcaDoEscritorio(marca, organizacaoSlug) {
  if (!marca?.propria) return;
  document.querySelectorAll(".admin-sidebar-brand .brand-wordmark, .admin-mobile-header .brand-wordmark").forEach(el => {
    el.textContent = marca.nome;
  });
  document.querySelectorAll(".zr-logo-link").forEach(link => link.setAttribute("aria-label", `${marca.nome} - Centro de Operações`));
  // Escritório com nome próprio e sem logo utilizável: o nome vira o texto visível da marca.
  const semLogoProprio = !marca.logo_url || (location.hostname === "app.zeregistra.com.br" && organizacaoSlug === "ze-registra");
  if (semLogoProprio && marca.nome && marca.nome !== NOME_PLATAFORMA) {
    document.querySelectorAll(".zr-logo-link").forEach(link => {
      const nome = link.querySelector(".zr-brand-name");
      if (!nome) return;
      nome.textContent = marca.nome;
      nome.hidden = false;
      link.querySelector(".zr-logo")?.setAttribute("hidden", "");
    });
  }
  // O cadastro da plataforma pode conter um avatar anterior. Preserve a arte
  // oficial após /me carregar, sem afetar a marca dos demais escritórios.
  const preservarPersonagem = location.hostname === "app.zeregistra.com.br"
    && organizacaoSlug === "ze-registra";
  if (marca.logo_url && !preservarPersonagem) {
    document.querySelectorAll(".admin-sidebar-brand .brand-avatar, .admin-mobile-header .brand-avatar, .zr-logo").forEach(img => {
      const padrao = img.src;
      img.referrerPolicy = "no-referrer";
      img.alt = marca.nome;
      // Logo externa indisponível: volta ao personagem padrão em vez de
      // deixar o ícone de imagem quebrada (revisão do Codex no PR #153).
      img.addEventListener("error", () => {
        img.src = img.classList.contains("zr-logo")
          ? (document.documentElement.classList.contains("zr-admin-dark") ? ADMIN_DARK_LOGO_URL : ADMIN_LOGO_URL)
          : padrao;
        img.alt = "";
      }, { once: true });
      img.src = marca.logo_url;
    });
  }
  if (marca.cor_primaria || marca.logo_url) {
    // CSP style-src 'self': a cor vem de uma folha servida pelo próprio servidor.
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = "/v1/auth/me/marca.css";
    document.head.appendChild(link);
  }
  document.title = document.title.split(NOME_PLATAFORMA).join(marca.nome);
}

const ADMIN_LOGO_URL = "/static/assets/ze-registra-logo-tema-claro.png";
const ADMIN_DARK_LOGO_URL = "/static/assets/ze-registra-logo-tema-escuro.png";
const ADMIN_THEME_KEY = "zr-panel-theme";
function lerTemaAdmin() {
  try {
    for (const chave of [ADMIN_THEME_KEY, "zr-theme"]) {
      const tema = localStorage.getItem(chave);
      if (tema === "light" || tema === "dark") return tema;
    }
  } catch { /* A preferência continua disponível nesta página sem armazenamento. */ }
  return "light";
}

const ADMIN_DEPARTAMENTOS = ["comercial", "finance", "juridico", "production", "configuracao"];

// Barra superior em 2 níveis (padrão do Centro de Operações): nível 1 com marca,
// busca rápida (Ctrl+K), notificações e perfil; nível 2 com os departamentos.
// Os departamentos com subitens abrem um submenu -- todas as telas continuam
// alcançáveis. Permissões são filtradas depois do /v1/auth/me (mais abaixo).
function createAdminShell() {
  const routeSection = adminSections.find(section => section.href === location.pathname)?.id;
  const activeSection = routeSection || document.body.dataset.adminSection || "overview";
  document.querySelector(".topbar")?.remove();

  const iconeSvg = (conteudo, tamanho = 16) => `<svg class="zr-icon" viewBox="0 0 24 24" width="${tamanho}" height="${tamanho}" stroke="currentColor" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${conteudo}</svg>`;
  const linkMarkup = (section) => `<a href="${section.href}" data-permission="${section.permission}" data-section-id="${section.id}"${section.parent ? ` data-submenu-parent="${section.parent}"` : ""} data-label="${section.label}" title="${section.label}"${section.id === activeSection ? ' aria-current="page"' : ""} class="${section.parent ? "admin-nav-subitem zr-dept-sublink" : "zr-dept-link"}${section.id === activeSection ? " active" : ""}">${section.parent ? "" : `<span class="zr-dept-icon">${navSymbolMarkup(section)}</span>`}<span>${section.label}</span></a>`;

  const topLevel = adminSections.filter(section => !section.parent);
  const deptItems = topLevel.map((section) => {
    const filhos = adminSections.filter(item => item.parent === section.id);
    const ativo = section.id === activeSection || filhos.some(item => item.id === activeSection);
    const toggle = filhos.length
      ? `<button class="zr-dept-toggle" type="button" data-submenu-toggle="${section.id}" aria-haspopup="true" aria-expanded="false" aria-label="Abrir submenu ${section.label}">${iconeSvg('<polyline points="6 9 12 15 18 9"/>', 14)}</button>`
      : "";
    const menu = filhos.length ? `<ul class="zr-dept-menu" aria-label="${section.label}">${filhos.map(filho => `<li>${linkMarkup(filho)}</li>`).join("")}</ul>` : "";
    return `<li class="zr-dept-item${ativo ? " is-active" : ""}" data-dept="${section.id}">${linkMarkup(section)}${toggle}${menu}</li>`;
  }).join("");

  const header = document.createElement("header");
  header.className = "zr-header sticky-top admin-shell-header";
  header.id = "admin-header";
  header.innerHTML = `
    <div class="zr-topbar">
      <div class="zr-brand">
        <button type="button" class="zr-mobile-toggle" id="btn-mobile-menu" aria-label="Abrir menu" aria-controls="dept-nav" aria-expanded="false" disabled>${iconeSvg('<line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="18" x2="21" y2="18"/>', 20)}</button>
        <a class="zr-logo-link" aria-label="Zé Registra - Centro de Operações">
          <img src="${ADMIN_LOGO_URL}" alt="Zé Registra" class="zr-logo" height="36" />
          <span class="zr-brand-name brand-wordmark" hidden></span>
          <span class="zr-divider" aria-hidden="true"></span>
          <span class="zr-title">Centro de<br/>Operações</span>
        </a>
      </div>
      <div class="zr-topbar-actions">
        <button type="button" class="zr-search-trigger" id="btn-global-search" aria-label="Buscar ferramenta" aria-haspopup="dialog" aria-keyshortcuts="Control+K Meta+K" disabled>
          ${iconeSvg('<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>')}
          <span class="zr-search-placeholder">Buscar ferramenta...</span>
          <kbd class="zr-kbd">Ctrl K</kbd>
        </button>
        <button type="button" class="zr-icon-btn zr-theme-toggle" id="btn-admin-theme" aria-label="Mudar para o modo escuro"></button>
        <div class="zr-notifications-wrapper" hidden>
          <a class="zr-icon-btn" id="btn-notifications" href="/admin/notificacoes" aria-label="Notificações">
            ${iconeSvg('<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>', 18)}
            <span class="zr-badge-unread" id="notifications-count" hidden>0</span>
          </a>
        </div>
        <div class="zr-profile-wrapper">
          <button type="button" class="zr-profile-btn" id="btn-user-profile" aria-label="Menu do usuário" aria-haspopup="true" aria-expanded="false" aria-controls="zr-profile-menu">
            <span class="zr-avatar" id="user-avatar-initials">··</span>
            <span class="zr-user-info">
              <span class="zr-user-name" id="user-display-name">Operador</span>
              <span class="zr-user-role" id="user-display-role">Carregando…</span>
            </span>
          </button>
          <div class="zr-profile-menu" id="zr-profile-menu" hidden>
            <small id="admin-current-user" role="status">Carregando conta…</small>
            <button id="admin-retry-session" type="button" hidden>Tentar novamente</button>
            <a href="/" target="_blank" rel="noopener">Abrir consulta pública</a>
            <button id="admin-logout" type="button">Sair</button>
          </div>
        </div>
      </div>
    </div>
    <nav class="zr-dept-nav" id="dept-nav" aria-label="Departamentos" hidden>
      <ul class="zr-dept-list" id="dept-nav-list">${deptItems}</ul>
    </nav>
  `;

  // A mesma preferência de painel e os ícones do site da Zé Registra.
  const temaBotao = header.querySelector("#btn-admin-theme");
  const logo = header.querySelector(".zr-logo");
  const sol = '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.93 4.93l1.42 1.42m11.3 11.3 1.42 1.42M4.93 19.07l1.42-1.42m11.3-11.3 1.42-1.42"/>';
  const lua = '<path d="M20.985 12.486a9 9 0 1 1-9.473-9.472c.405-.022.619.46.402.801a6.5 6.5 0 0 0 8.27 8.27c.342-.217.823-.004.8.401"/>';
  function mostrarTema(tema) {
    const escuro = tema === "dark";
    document.documentElement.classList.toggle("zr-admin-dark", escuro);
    const destino = escuro ? "claro" : "escuro";
    temaBotao.setAttribute("aria-label", `Mudar para o modo ${destino}`);
    temaBotao.title = `Modo ${destino}`;
    temaBotao.innerHTML = iconeSvg(escuro ? lua : sol, 18);
    const arte = logo.getAttribute("src");
    if (arte === ADMIN_LOGO_URL || arte === ADMIN_DARK_LOGO_URL) {
      logo.src = escuro ? ADMIN_DARK_LOGO_URL : ADMIN_LOGO_URL;
    }
  }
  mostrarTema(lerTemaAdmin());
  temaBotao.addEventListener("click", () => {
    const tema = document.documentElement.classList.contains("zr-admin-dark") ? "light" : "dark";
    mostrarTema(tema);
    try { localStorage.setItem(ADMIN_THEME_KEY, tema); } catch { /* Tema aplicado nesta página. */ }
  });
  window.addEventListener("storage", event => {
    if (event.key === ADMIN_THEME_KEY || event.key === "zr-theme" || event.key === null) mostrarTema(lerTemaAdmin());
  });

  const searchDialog = document.createElement("dialog");
  searchDialog.className = "zr-search-dialog";
  searchDialog.id = "zr-search-dialog";
  searchDialog.setAttribute("aria-label", "Buscar ferramenta");
  searchDialog.innerHTML = `
    <form method="dialog" class="zr-search-form" role="search">
      <input id="zr-search-input" type="search" placeholder="Buscar ferramenta..." autocomplete="off" aria-label="Buscar ferramenta" />
      <ul id="zr-search-results" class="zr-search-results" role="listbox"></ul>
      <p class="zr-search-hint"><kbd class="zr-kbd">↑↓</kbd> navegar · <kbd class="zr-kbd">Enter</kbd> abrir · <kbd class="zr-kbd">Esc</kbd> fechar</p>
    </form>
  `;

  const nav = header.querySelector("#dept-nav");
  const mobileToggle = header.querySelector("#btn-mobile-menu");
  function setMenu(open) {
    document.body.classList.toggle("zr-nav-open", open);
    mobileToggle.setAttribute("aria-expanded", String(open));
  }
  mobileToggle.addEventListener("click", () => setMenu(!document.body.classList.contains("zr-nav-open")));

  // Submenus dos departamentos (clique/teclado; no desktop também abre com hover via CSS).
  function fecharSubmenus(exceto) {
    header.querySelectorAll(".zr-dept-item.is-open").forEach(item => {
      if (item === exceto) return;
      item.classList.remove("is-open");
      item.querySelector("[data-submenu-toggle]")?.setAttribute("aria-expanded", "false");
    });
  }
  nav.addEventListener("click", (event) => {
    const toggle = event.target.closest("[data-submenu-toggle]");
    if (toggle) {
      const item = toggle.closest(".zr-dept-item");
      const abrir = !item.classList.contains("is-open");
      header.classList.remove("zr-dismissed");
      fecharSubmenus(item);
      item.classList.toggle("is-open", abrir);
      toggle.setAttribute("aria-expanded", String(abrir));
      return;
    }
    // Departamento sem link próprio (só subitens): o rótulo também abre o submenu.
    const semHref = event.target.closest("a.zr-dept-link:not([href])");
    if (semHref) { semHref.closest(".zr-dept-item").querySelector("[data-submenu-toggle]")?.click(); return; }
    if (event.target.closest("a")) setMenu(false);
  });
  document.addEventListener("click", (event) => { if (!event.target.closest(".zr-dept-item")) fecharSubmenus(); });
  header.addEventListener("mouseleave", () => header.classList.remove("zr-dismissed"));

  // Perfil.
  const profileBtn = header.querySelector("#btn-user-profile");
  const profileMenu = header.querySelector("#zr-profile-menu");
  function setProfile(open) {
    profileMenu.hidden = !open;
    profileBtn.setAttribute("aria-expanded", String(open));
  }
  profileBtn.addEventListener("click", () => setProfile(profileMenu.hidden));
  document.addEventListener("click", (event) => { if (!event.target.closest(".zr-profile-wrapper")) setProfile(false); });

  // Busca rápida (Ctrl/Cmd+K): lista as ferramentas que o operador pode acessar.
  const searchInput = searchDialog.querySelector("#zr-search-input");
  const searchResults = searchDialog.querySelector("#zr-search-results");
  let resultadoAtivo = 0;
  function ferramentasDisponiveis() {
    const vistos = new Set();
    return [...header.querySelectorAll(".zr-dept-nav a[href]")].map(link => ({ label: link.dataset.label || link.textContent.trim(), href: link.getAttribute("href") }))
      .filter(item => { const chave = `${item.label}|${item.href}`; if (vistos.has(chave)) return false; vistos.add(chave); return true; });
  }
  const normalizarBusca = texto => texto.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();
  function renderResultados() {
    const termo = normalizarBusca(searchInput.value);
    const itens = ferramentasDisponiveis().filter(item => !termo || normalizarBusca(item.label).includes(termo));
    resultadoAtivo = Math.min(resultadoAtivo, Math.max(itens.length - 1, 0));
    searchResults.innerHTML = itens.length
      ? itens.map((item, indice) => `<li role="option" aria-selected="${indice === resultadoAtivo}"><a href="${item.href}" class="${indice === resultadoAtivo ? "is-active" : ""}">${item.label}</a></li>`).join("")
      : '<li class="zr-search-empty">Nenhuma ferramenta encontrada.</li>';
  }
  const searchTrigger = header.querySelector("#btn-global-search");
  function abrirBusca() {
    if (searchTrigger.disabled) return;
    if (!searchDialog.open) searchDialog.showModal();
    searchInput.value = "";
    resultadoAtivo = 0;
    renderResultados();
    searchInput.focus();
  }
  searchTrigger.addEventListener("click", abrirBusca);
  searchInput.addEventListener("input", () => { resultadoAtivo = 0; renderResultados(); });
  searchInput.addEventListener("keydown", (event) => {
    const links = [...searchResults.querySelectorAll("a")];
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!links.length) return;
      resultadoAtivo = (resultadoAtivo + (event.key === "ArrowDown" ? 1 : -1) + links.length) % links.length;
      renderResultados();
    } else if (event.key === "Enter") {
      event.preventDefault();
      links[resultadoAtivo]?.click();
    }
  });
  searchDialog.addEventListener("click", (event) => { if (event.target === searchDialog) searchDialog.close(); });
  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      if (searchDialog.open) searchDialog.close(); else abrirBusca();
    } else if (event.key === "Escape") {
      if (searchDialog.open) {
        event.preventDefault();
        searchDialog.close();
        return;
      }
      fecharSubmenus();
      header.classList.add("zr-dismissed");
      setProfile(false);
      setMenu(false);
    }
  });

  document.body.prepend(searchDialog);
  document.body.prepend(header);
}

const adminThemeSheet = document.createElement("link");
adminThemeSheet.rel = "stylesheet";
adminThemeSheet.href = "/static/admin-theme.css?v=1";
document.head.appendChild(adminThemeSheet);
createAdminShell();

// Assistente (IA) -- widget flutuante global (achado do usuário,
// 11/09/2026): disponível em toda tela admin, para qualquer usuário
// autenticado. Não duplica a tela dedicada (/admin/assistente): lá o
// lançador flutuante fica escondido, a página já é o chat em tela cheia.
function createAssistenteWidget() {
  if (document.body.dataset.adminSection === "assistente") return;
  const historico = [];
  let aberto = false;

  const lancador = document.createElement("button");
  lancador.type = "button";
  lancador.className = "assistente-widget-launcher";
  lancador.setAttribute("aria-label", "Abrir Zezinho das Marcas");
  lancador.innerHTML = `<img src="${ADMIN_CHARACTER_URL}" alt="" />`;

  const painel = document.createElement("section");
  painel.className = "assistente-widget-panel";
  painel.hidden = true;
  painel.innerHTML = `
    <header class="assistente-widget-header">
      <strong>Zezinho das Marcas</strong>
      <button type="button" data-widget-fechar aria-label="Fechar">×</button>
    </header>
    <div class="assistente-widget-body" id="assistente-widget-body">
      <div class="assistente-widget-msg assistente-widget-msg-model"><p>Oi! Eu sou o Zezinho das Marcas. Pergunte sobre os leads da sua organização.</p></div>
    </div>
    <form class="assistente-widget-form" id="assistente-widget-form">
      <textarea id="assistente-widget-input" maxlength="500" rows="1" placeholder="Digite sua pergunta…" required></textarea>
      <button type="submit">Enviar</button>
    </form>
  `;

  document.body.append(lancador, painel);

  const corpo = painel.querySelector("#assistente-widget-body");
  const form = painel.querySelector("#assistente-widget-form");
  const input = painel.querySelector("#assistente-widget-input");

  function escaparHtml(texto) {
    const node = document.createElement("span");
    node.textContent = texto ?? "";
    return node.innerHTML;
  }

  function adicionarMensagem(papel, texto) {
    const bloco = document.createElement("div");
    bloco.className = `assistente-widget-msg assistente-widget-msg-${papel}`;
    bloco.innerHTML = `<p>${escaparHtml(texto).replace(/\n/g, "<br>")}</p>`;
    corpo.appendChild(bloco);
    corpo.scrollTop = corpo.scrollHeight;
    return bloco;
  }

  function alternarPainel(mostrar) {
    aberto = mostrar ?? !aberto;
    painel.hidden = !aberto;
    if (aberto) input.focus();
  }

  lancador.addEventListener("click", () => alternarPainel());
  painel.querySelector("[data-widget-fechar]").addEventListener("click", () => alternarPainel(false));

  form.addEventListener("submit", async event => {
    event.preventDefault();
    const pergunta = input.value.trim();
    if (!pergunta) return;
    adicionarMensagem("user", pergunta);
    input.value = "";
    const botao = form.querySelector("button");
    input.disabled = true;
    botao.disabled = true;
    const carregando = adicionarMensagem("model", "Consultando…");
    carregando.classList.add("assistente-widget-msg-loading");
    try {
      const response = await fetch("/v1/admin/assistente/perguntar", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pergunta, historico }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "Não foi possível consultar o assistente.");
      carregando.remove();
      adicionarMensagem("model", data.resposta);
      historico.push({ role: "user", texto: pergunta }, { role: "model", texto: data.resposta });
      if (historico.length > 12) historico.splice(0, historico.length - 12);
    } catch (error) {
      carregando.remove();
      adicionarMensagem("error", error.message || "Não foi possível consultar o assistente.");
    } finally {
      input.disabled = false;
      botao.disabled = false;
      input.focus();
    }
  });
}
createAssistenteWidget();

// Calculadora simples -- widget flutuante restrito ao módulo financeiro
// (pedido do usuário, 22/09/2026): aritmética básica, sem chamada nenhuma
// ao backend, pra ajudar o operador a conferir valores antes de lançar
// uma conta. Fica ao lado do lançador do Zezinho (bottom-right).
function createCalculadoraWidget() {
  if (document.body.dataset.adminSection !== "finance") return;

  const lancador = document.createElement("button");
  lancador.type = "button";
  lancador.className = "calculadora-widget-launcher";
  lancador.setAttribute("aria-label", "Abrir calculadora");
  lancador.textContent = "=";

  const painel = document.createElement("section");
  painel.className = "calculadora-widget-panel";
  painel.hidden = true;
  painel.innerHTML = `
    <header class="calculadora-widget-header">
      <strong>Calculadora</strong>
      <button type="button" data-widget-fechar aria-label="Fechar">×</button>
    </header>
    <div class="calculadora-widget-display" id="calculadora-widget-display">0</div>
    <div class="calculadora-widget-grid">
      <button type="button" data-acao="limpar" class="calculadora-op">C</button>
      <button type="button" data-acao="apagar" class="calculadora-op">⌫</button>
      <button type="button" data-acao="porcento" class="calculadora-op">%</button>
      <button type="button" data-operador="/" class="calculadora-op">÷</button>
      <button type="button" data-digito="7">7</button>
      <button type="button" data-digito="8">8</button>
      <button type="button" data-digito="9">9</button>
      <button type="button" data-operador="*" class="calculadora-op">×</button>
      <button type="button" data-digito="4">4</button>
      <button type="button" data-digito="5">5</button>
      <button type="button" data-digito="6">6</button>
      <button type="button" data-operador="-" class="calculadora-op">−</button>
      <button type="button" data-digito="1">1</button>
      <button type="button" data-digito="2">2</button>
      <button type="button" data-digito="3">3</button>
      <button type="button" data-operador="+" class="calculadora-op">+</button>
      <button type="button" data-digito="0" class="calculadora-zero">0</button>
      <button type="button" data-digito=",">,</button>
      <button type="button" data-acao="igual" class="calculadora-igual">=</button>
    </div>
  `;

  document.body.append(lancador, painel);

  const visor = painel.querySelector("#calculadora-widget-display");
  let aberto = false;
  let atual = "0";
  let acumulado = null;
  let operadorPendente = null;
  let reiniciarVisor = false;

  function atualizarVisor() {
    visor.textContent = atual.replace(".", ",");
  }

  function calcular(a, operador, b) {
    switch (operador) {
      case "+": return a + b;
      case "-": return a - b;
      case "*": return a * b;
      case "/": return b === 0 ? NaN : a / b;
      default: return b;
    }
  }

  function alternarPainel(mostrar) {
    aberto = mostrar ?? !aberto;
    painel.hidden = !aberto;
  }

  lancador.addEventListener("click", () => alternarPainel());
  painel.querySelector("[data-widget-fechar]").addEventListener("click", () => alternarPainel(false));

  painel.querySelector(".calculadora-widget-grid").addEventListener("click", event => {
    const botao = event.target.closest("button");
    if (!botao) return;
    const { digito, operador, acao } = botao.dataset;

    if (digito !== undefined) {
      if (digito === "," && atual.includes(".")) return;
      if (reiniciarVisor || atual === "0") {
        atual = digito === "," ? "0." : digito === "0" ? "0" : digito;
        reiniciarVisor = false;
      } else {
        atual += digito === "," ? "." : digito;
      }
      atualizarVisor();
      return;
    }

    if (operador) {
      if (acumulado !== null && operadorPendente && !reiniciarVisor) {
        atual = String(calcular(acumulado, operadorPendente, Number(atual.replace(",", "."))));
      }
      acumulado = Number(atual.replace(",", "."));
      operadorPendente = operador;
      reiniciarVisor = true;
      return;
    }

    if (acao === "limpar") {
      atual = "0";
      acumulado = null;
      operadorPendente = null;
      reiniciarVisor = false;
      atualizarVisor();
      return;
    }
    if (acao === "apagar") {
      atual = atual.length > 1 ? atual.slice(0, -1) : "0";
      // Apagar um resultado negativo (ex.: "-2") pode deixar só o sinal --
      // "-" sozinho quebraria Number(atual) na próxima operação.
      if (atual === "-") atual = "0";
      atualizarVisor();
      return;
    }
    if (acao === "porcento") {
      atual = String(Number(atual.replace(",", ".")) / 100);
      atualizarVisor();
      return;
    }
    if (acao === "igual") {
      if (operadorPendente !== null && acumulado !== null) {
        const resultado = calcular(acumulado, operadorPendente, Number(atual.replace(",", ".")));
        atual = Number.isFinite(resultado) ? String(Math.round(resultado * 100) / 100) : "Erro";
      }
      acumulado = null;
      operadorPendente = null;
      reiniciarVisor = true;
      atualizarVisor();
    }
  });
}
createCalculadoraWidget();

function aplicarSessaoAdmin(user) {
  document.querySelector("#admin-current-user").textContent = `${user.nome} · ${user.organizacao?.nome || user.perfil}`;
  aplicarMarcaDoEscritorio(user.organizacao?.marca, user.organizacao?.slug);
  // Perfil do operador no cabeçalho.
  const partesNome = String(user.nome || "").trim().split(/\s+/).filter(Boolean);
  const iniciais = ((partesNome[0]?.[0] || "") + (partesNome.length > 1 ? partesNome[partesNome.length - 1][0] : "")).toUpperCase() || "Z";
  document.querySelector("#user-avatar-initials").textContent = iniciais;
  document.querySelector("#user-display-name").textContent = partesNome[0] || "Operador";
  document.querySelector("#user-display-role").textContent = user.perfil || "";
  // A sessão atual traz as chaves já filtradas pelo plano. O fallback mantém
  // compatibilidade com versões anteriores da API durante a publicação.
  const permissoesEfetivas = Array.isArray(user.permissoes_efetivas)
    ? new Set(user.permissoes_efetivas) : null;
  const temPermissao = permissao => permissoesEfetivas
    ? permissoesEfetivas.has(permissao)
    : user.superadmin || user.perfil === "administrador" || (user.permissoes || []).includes(permissao);
  document.querySelectorAll(".zr-dept-nav a").forEach(link => {
    const section = adminSections.find(item => item.id === link.dataset.sectionId);
    if (section?.id === "production" && user.perfil === "financeiro") {
      link.href = "/admin/producao/log-financeiro";
      link.dataset.permission = "finance.view";
    }
    const permissions = section?.permissions || [link.dataset.permission];
    if ((section?.profiles && !section.profiles.includes(user.perfil))
      || (section?.superadmin ? !user.superadmin : !permissions.includes("*") && !permissions.some(temPermissao))) {
      if (section?.parent) link.closest("li")?.remove();
      else link.remove();
    }
  });
  document.querySelectorAll(".zr-dept-item").forEach(item => {
    const filhosRestantes = item.querySelectorAll(".zr-dept-menu a").length;
    const linkProprio = item.querySelector(":scope > a");
    if (!linkProprio && !filhosRestantes) { item.remove(); return; }
    if (!linkProprio) {
      // Sem permissão no departamento em si, mas com subitens liberados: a aba vira um rótulo que abre o submenu.
      const rotulo = document.createElement("a");
      rotulo.className = "zr-dept-link";
      rotulo.dataset.sectionId = item.dataset.dept;
      rotulo.innerHTML = `<span>${adminSections.find(sec => sec.id === item.dataset.dept)?.label || ""}</span>`;
      item.prepend(rotulo);
    }
    if (!filhosRestantes) { item.querySelector("[data-submenu-toggle]")?.remove(); item.querySelector(".zr-dept-menu")?.remove(); }
  });
  const linksDoMenu = [...document.querySelectorAll(".zr-dept-nav a[href]")];
  const destinoPadrao = user.destino || "/admin";
  const destinoNoMenu = adminSections.some(secao => secao.href === destinoPadrao);
  const linkAtual = linksDoMenu.find(link => link.getAttribute("aria-current") === "page");
  const destino = destinoNoMenu && !linksDoMenu.some(link => link.getAttribute("href") === destinoPadrao)
    ? (linkAtual || linksDoMenu[0])?.getAttribute("href")
    : destinoPadrao;
  if (destino) document.querySelector(".zr-logo-link").href = destino;
  if (temPermissao("dashboard.view")) {
    document.querySelector(".zr-notifications-wrapper").hidden = false;
    carregarContadorNotificacoes();
  }
  document.querySelector("#dept-nav").hidden = false;
  document.querySelector("#btn-mobile-menu").disabled = false;
  document.querySelector("#btn-global-search").disabled = false;
  document.querySelector("#admin-retry-session").hidden = true;
}

function mostrarFalhaSessaoAdmin(erro) {
  if (erro.status === 401) { location.href = "/login"; return; }
  if (erro.status === 403 && erro.detail === "Configuracao de MFA obrigatoria") {
    location.href = "/configurar-mfa";
    return;
  }
  if (erro.status === 403 && erro.detail === "Troca de senha obrigatoria") {
    location.href = "/alterar-senha";
    return;
  }
  const status = "Não foi possível carregar a conta.";
  document.querySelector("#admin-current-user").textContent = status;
  document.querySelector("#user-display-role").textContent = "Conta indisponível";
  // Relatórios oferece sua própria ação de nova tentativa na página.
  document.querySelector("#admin-retry-session").hidden = document.body.dataset.adminSection === "reports";
}

function consultarSessaoAdmin() {
  // A interface já apresenta a falha. Outros consumidores ainda recebem o erro.
  window.ZRAdminSession.load().catch(() => {});
}
document.querySelector("#admin-retry-session").addEventListener("click", consultarSessaoAdmin);
consultarSessaoAdmin();
// Contador de não lidas do sino do cabeçalho (mesmo endpoint de rotinas usado no painel).
async function carregarContadorNotificacoes() {
  const resposta = await originalFetch("/v1/admin/notificacoes/rotinas").catch(() => null);
  if (!resposta || !resposta.ok) return;
  const dados = await resposta.json().catch(() => null);
  const total = Number(dados?.total || 0);
  const badge = document.querySelector("#notifications-count");
  if (!badge) return;
  badge.hidden = total <= 0;
  badge.textContent = total > 99 ? "99+" : String(total);
  document.querySelector("#btn-notifications")?.setAttribute("aria-label", total > 0 ? `Notificações (${total} pendentes)` : "Notificações");
}
document.querySelector("#admin-logout").addEventListener("click", async () => {
  await fetch("/v1/auth/logout", { method: "POST" }); location.href = "/login";
});

// Fase 3 da central de atualizações (continuação da Fase 2,
// app.api.atualizacoes): faixa não-bloqueante no topo de toda tela admin
// avisando de atualizações pendentes de leitura, com destaque para
// críticas -- reaproveita os endpoints da Fase 2 (a Fase 2 já tinha a
// página /admin/atualizacoes, só faltava o aviso proativo). Correção
// crítica nunca tem botão de adiar (leitura_obrigatoria=true e
// pode_adiar=false vêm calculados assim pelo backend); nunca é modal.
async function carregarAtualizacoesPendentes() {
  // R11: falha de rede na leitura do banner não pode virar rejeição não
  // tratada -- o aviso é complementar, então falha silenciosa aqui é ok.
  const resposta = await originalFetch("/v1/admin/atualizacoes").catch(() => null);
  if (!resposta || !resposta.ok) return;
  const dados = await resposta.json();
  const agora = new Date();
  const pendentes = dados.novidades.filter((item) => {
    if (item.estado.confirmada_em) return false;
    if (item.estado.adiada_ate && new Date(item.estado.adiada_ate) > agora) return false;
    return true;
  });
  renderAtualizacoesBanner(pendentes);
}

function escapeAdminHtml(value) {
  const element = document.createElement("span");
  element.textContent = value ?? "";
  return element.innerHTML;
}

// R03 (plano de correções 17/11/2026): nas rotas do Centro de Operações o
// histórico de versões sai do caminho da operação -- resumo compacto com
// link para a central; só avisos críticos abrem expandidos. Expandir ou
// recolher o resumo não grava leitura; confirmação e adiamento seguem os
// mesmos contratos. As demais áreas admin mantêm a apresentação anterior.
const CENTRO_COMPACTO_SECTIONS = new Set(["leads", "consulta"]);

function renderAtualizacoesBanner(itens) {
  document.querySelector("#admin-atualizacoes-banner")?.remove();
  if (!itens.length) return;
  const avisoItem = (item) => `
    <article class="admin-aviso-item ${item.classificacao === "critica" ? "is-critico" : ""}" data-atualizacao-id="${item.id}">
      <div>
        <strong>${item.classificacao === "critica" ? "Atualização crítica" : "Nova versão"} · ${escapeAdminHtml(item.versao)}</strong>
        <span>${escapeAdminHtml(item.titulo)}</span>
      </div>
      <p>${escapeAdminHtml(item.impacto_usuario)}</p>
      <div class="admin-aviso-acoes">
        <button type="button" class="${item.leitura_obrigatoria ? "primary-button" : "secondary-button"}" data-confirmar-atualizacao="${item.id}">${item.leitura_obrigatoria ? "Confirmar leitura" : "Dispensar"}</button>
        ${item.pode_adiar ? `<button type="button" class="secondary-button" data-adiar-atualizacao="${item.id}">Lembrar em 7 dias</button>` : ""}
        <a class="secondary-button" href="/admin/atualizacoes">Ver central de atualizações</a>
      </div>
    </article>`;
  const compacto = CENTRO_COMPACTO_SECTIONS.has(document.body?.dataset.adminSection || "");
  const criticos = itens.filter(item => item.classificacao === "critica");
  const comuns = itens.filter(item => item.classificacao !== "critica");
  const banner = document.createElement("div");
  banner.id = "admin-atualizacoes-banner";
  banner.className = "admin-avisos-banner";
  banner.innerHTML = compacto
    ? `<p class="admin-avisos-resumo">${itens.length} aviso${itens.length === 1 ? "" : "s"} da plataforma${criticos.length ? ` (${criticos.length} crítico${criticos.length === 1 ? "" : "s"})` : ""} · <a href="/admin/atualizacoes">Abrir central de atualizações</a>${comuns.length ? ` <button type="button" class="secondary-button" data-toggle-avisos aria-expanded="false">Ver avisos (${comuns.length})</button>` : ""}</p>${criticos.map(avisoItem).join("")}${comuns.length ? `<div class="admin-avisos-extra" hidden>${comuns.map(avisoItem).join("")}</div>` : ""}`
    : itens.map(avisoItem).join("");
  // Prepend dentro de .admin-main (nunca document.body): o sidebar é
  // position:fixed e todo o conteúdo já tem margin-left pra não ficar por
  // baixo dele -- um banner solto no body ficava com metade do texto
  // escondida atrás do sidebar (achado do usuário, captura de tela).
  (document.querySelector(".admin-main") || document.body).prepend(banner);
  banner.querySelector("[data-toggle-avisos]")?.addEventListener("click", event => {
    const botao = event.currentTarget;
    const extra = banner.querySelector(".admin-avisos-extra");
    const expanded = botao.getAttribute("aria-expanded") === "true";
    botao.setAttribute("aria-expanded", String(!expanded));
    botao.textContent = expanded ? `Ver avisos (${comuns.length})` : "Ocultar avisos";
    extra.hidden = expanded;
  });
  // R11: dispensar/confirmar falhava em silêncio e deixava o botão
  // desabilitado para sempre em rejeição de rede; agora toda falha reativa
  // o botão e mostra mensagem acionável junto ao aviso (sem roubar o foco).
  const erroBanner = document.createElement("p");
  erroBanner.className = "admin-avisos-erro status-message error";
  erroBanner.setAttribute("role", "status");
  erroBanner.hidden = true;
  banner.appendChild(erroBanner);
  const mostrarErro = (texto) => { erroBanner.textContent = texto; erroBanner.hidden = false; };
  banner.querySelectorAll("[data-confirmar-atualizacao]").forEach((botao) => {
    botao.addEventListener("click", async () => {
      botao.disabled = true;
      erroBanner.hidden = true;
      try {
        const resposta = await fetch(`/v1/admin/atualizacoes/${botao.dataset.confirmarAtualizacao}/confirmar-leitura`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ confirmar: true }),
        });
        if (resposta.ok) banner.querySelector(`[data-atualizacao-id="${botao.dataset.confirmarAtualizacao}"]`)?.remove();
        else mostrarErro(resposta.status === 401 ? "Sua sessão expirou. Entre novamente e repita a confirmação." : "Não foi possível registrar a leitura agora. Tente novamente.");
      } catch {
        mostrarErro("Sem conexão com o servidor. Verifique sua internet e tente novamente.");
      } finally {
        botao.disabled = false;
      }
      if (!banner.querySelector(".admin-aviso-item")) banner.remove();
    });
  });
  banner.querySelectorAll("[data-adiar-atualizacao]").forEach((botao) => {
    botao.addEventListener("click", async () => {
      botao.disabled = true;
      erroBanner.hidden = true;
      try {
        const resposta = await fetch(`/v1/admin/atualizacoes/${botao.dataset.adiarAtualizacao}/adiar`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ dias: 7 }),
        });
        if (resposta.ok) banner.querySelector(`[data-atualizacao-id="${botao.dataset.adiarAtualizacao}"]`)?.remove();
        else mostrarErro(resposta.status === 401 ? "Sua sessão expirou. Entre novamente e repita o adiamento." : "Não foi possível adiar o aviso agora. Tente novamente.");
      } catch {
        mostrarErro("Sem conexão com o servidor. Verifique sua internet e tente novamente.");
      } finally {
        botao.disabled = false;
      }
      if (!banner.querySelector(".admin-aviso-item")) banner.remove();
    });
  });
}

carregarAtualizacoesPendentes();

// Corrige textos legados com mojibake sem alterar dados persistidos.
function normalizarEncodingVisual() {
  const mapa = { "Ã§": "ç", "Ã£": "ã", "Ã¡": "á", "Ã©": "é", "Ã³": "ó", "Ãº": "ú", "Ã‰": "É", "Ãš": "Ú", "Ã§Ã£o": "ção", "â€”": "—", "â€“": "–", "â€¦": "…", "Â·": "·", "Ã—": "×" };
  const corrigir = (valor) => Object.entries(mapa).reduce((texto, [ruim, bom]) => texto.split(ruim).join(bom), valor);
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const textos = [];
  while (walker.nextNode()) textos.push(walker.currentNode);
  textos.forEach(node => { node.nodeValue = corrigir(node.nodeValue); });
  document.querySelectorAll("[title], [aria-label], input[placeholder]").forEach(el => {
    ["title", "aria-label", "placeholder"].forEach(attr => { if (el.hasAttribute(attr)) el.setAttribute(attr, corrigir(el.getAttribute(attr))); });
  });
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", normalizarEncodingVisual, { once: true });
else normalizarEncodingVisual();
new MutationObserver(() => normalizarEncodingVisual()).observe(document.body, { childList: true, subtree: true });
