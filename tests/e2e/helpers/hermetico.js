// Ambiente hermético compartilhado pelos specs visuais e de acessibilidade:
// HTML e assets saem de app/web, a API é simulada e o relógio é fixo.
const fs = require("fs");
const path = require("path");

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
  ["admin-juridico", "/admin/operacao-juridica", "admin-juridico.html"],
  ["admin-producao", "/admin/producao", "admin-producao.html"],
];
const ARQUIVO_POR_URL = new Map([...PUBLICAS, ...ADMIN].map(([, url, arquivo]) => [url, arquivo]));
const TIPOS = { ".css": "text/css", ".js": "text/javascript", ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml", ".webp": "image/webp", ".woff2": "font/woff2", ".ico": "image/x-icon" };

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
    if (p.startsWith("/v1/")) return route.fulfill({ json: {} });
    const arquivo = ARQUIVO_POR_URL.get(p);
    if (!arquivo) return route.fulfill({ status: 404, body: p });
    return route.fulfill({ contentType: "text/html; charset=utf-8", body: fs.readFileSync(path.join(web, arquivo), "utf8") });
  });
}

module.exports = { ORIGEM, PUBLICAS, ADMIN, preparar };
