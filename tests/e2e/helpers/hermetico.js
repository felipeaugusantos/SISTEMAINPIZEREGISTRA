// Ambiente hermético compartilhado pelos specs visuais e de acessibilidade:
// HTML e assets saem de app/web, a API é simulada e o relógio é fixo.
const fs = require("fs");
const path = require("path");

const RESPOSTAS_ADMIN = require("./respostas-admin");
const web = path.resolve(__dirname, "../../../app/web");
const ORIGEM = "http://visual.test";

const PUBLICAS = [
  ["inicio", "/", "index.html"],
  ["sobre", "/sobre", "sobre.html"],
  ["contato", "/contato", "contato.html"],
  ["privacidade", "/privacidade", "privacidade.html"],
  ["login", "/login", "login.html"],
  ["esqueci-senha", "/esqueci-senha", "esqueci-senha.html"],
  ["buscar-gratuita", "/buscar-gratuita", "buscar-gratuita.html"],
  ["checkout-retorno", "/contratacao/retorno", "checkout-retorno.html"],
];
const ADMIN = [
  ["admin-painel", "/admin", "admin.html"],
  ["admin-leads", "/admin/leads", "admin-leads.html"],
  ["admin-crm", "/admin/crm", "admin-crm.html"],
  ["admin-financeiro", "/admin/financeiro", "admin-financeiro.html"],
  ["admin-financeiro-fluxo", "/admin/financeiro/fluxo-de-caixa", "admin-financeiro-fluxo.html"],
  ["admin-juridico", "/admin/operacao-juridica", "admin-juridico.html"],
  ["admin-producao", "/admin/producao", "admin-producao.html"],
];
const ARQUIVO_POR_URL = new Map([...PUBLICAS, ...ADMIN].map(([, url, arquivo]) => [url, arquivo]));
const TIPOS = { ".css": "text/css", ".js": "text/javascript", ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml", ".webp": "image/webp", ".woff2": "font/woff2", ".ico": "image/x-icon" };

// Respostas simuladas do Financeiro: sem elas a tela recebe `{}` e quebra em
// `.map` de campos ausentes, e a referência visual congelaria a mensagem de erro.
// Datas relativas ao relógio fixado em preparar() (15/01/2026).
const FINANCEIRO = {
  "/v1/admin/financeiro": {
    resumo: {
      receber_aberto: 8500, pagar_aberto: 3200, recebido_mes: 4200, pago_mes: 1500, vencido: 900,
      receber_vencido: 900, pagar_vencido: 0, vence_hoje: 0, vence_7_dias: 1800,
      parcelas_vencidas: 1, parcelas_hoje: 0, parcelas_7_dias: 2,
    },
    itens: [
      {
        id: 1, tipo: "receber", descricao: "Honorários — registro de marca", empresa: "Acme Ltda", categoria: "Serviços",
        forma_pagamento: "Boleto", conta_contabil: "3.1.01 · Receita de serviços", competencia: "2026-01-01",
        valor_total: 1800, status: "aberto", proposta_id: null, lead_id: null,
        parcelas: [
          { id: 11, numero: 1, vencimento: "2026-01-10", valor: 900, status: "atrasada" },
          { id: 12, numero: 2, vencimento: "2026-02-10", valor: 900, status: "aberta" },
        ],
      },
      {
        id: 2, tipo: "pagar", descricao: "Taxa INPI — depósito", empresa: "INPI", categoria: "Taxas",
        forma_pagamento: "PIX", conta_contabil: "4.2.01 · Taxas e retribuições", competencia: "2026-01-01",
        valor_total: 1500, status: "pago", proposta_id: null, lead_id: null,
        parcelas: [{ id: 21, numero: 1, vencimento: "2026-01-05", valor: 1500, status: "paga" }],
      },
    ],
    total: 2, limite: 100, deslocamento: 0,
  },
  "/v1/admin/financeiro/referencias": { empresas: [], categorias: [], formas_pagamento: [], contas_contabeis: [] },
};

async function preparar(page) {
  await page.clock.setFixedTime(new Date("2026-01-15T12:00:00-03:00"));
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== ORIGEM) return route.abort();
    const p = url.pathname;
    if (p.startsWith("/static/")) {
      const arquivo = path.join(web, p);
      if (!arquivo.startsWith(web) || !fs.existsSync(arquivo)) return route.fulfill({ status: 404, body: "" });
      return route.fulfill({ body: fs.readFileSync(arquivo), contentType: TIPOS[path.extname(arquivo)] || "application/octet-stream" });
    }
    if (p === "/v1/auth/me") {
      return route.fulfill({ json: { nome: "Equipe teste", perfil: "administrador", permissoes: [], organizacao: { marca: null, slug: "ze-registra" } } });
    }
    if (p.endsWith("/marca.css")) return route.fulfill({ contentType: "text/css", body: "" });
    if (FINANCEIRO[p]) return route.fulfill({ json: FINANCEIRO[p] });
    if (RESPOSTAS_ADMIN[p]) return route.fulfill({ json: RESPOSTAS_ADMIN[p] });
    if (p.startsWith("/v1/")) return route.fulfill({ json: {} });
    const arquivo = ARQUIVO_POR_URL.get(p);
    if (!arquivo) return route.fulfill({ status: 404, body: p });
    return route.fulfill({ contentType: "text/html; charset=utf-8", body: fs.readFileSync(path.join(web, arquivo), "utf8") });
  });
}

module.exports = { ORIGEM, PUBLICAS, ADMIN, preparar };
