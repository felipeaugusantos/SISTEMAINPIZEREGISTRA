// Regressão visual das telas principais (público + admin).
//
// Hermético: as páginas HTML e os assets saem do disco (app/web) e a API é
// simulada, então não depende de servidor, banco nem rede. O relógio é fixado
// e animações/fontes externas são neutralizadas para o resultado ser estável.
//
// As imagens de referência ficam em z-visual-regression.spec.js-snapshots/ e
// valem só para Linux (a CI e o container usam Linux). Para atualizá-las depois
// de uma mudança visual intencional:
//   npx playwright test z-visual-regression --update-snapshots
const fs = require("fs");
const path = require("path");
const { test, expect } = require("@playwright/test");

const web = path.resolve(__dirname, "../../app/web");
const ORIGEM = "http://visual.test";

const PUBLICAS = [
  ["inicio", "/", "index.html"],
  ["sobre", "/sobre", "sobre.html"],
  ["contato", "/contato", "contato.html"],
  ["privacidade", "/privacidade", "privacidade.html"],
  ["login", "/login", "login.html"],
  ["esqueci-senha", "/esqueci-senha", "esqueci-senha.html"],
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

async function capturar(page, nome, opcoes) {
  await page.evaluate(() => document.fonts.ready);
  await page.waitForLoadState("networkidle");
  await expect(page).toHaveScreenshot(`${nome}.png`, {
    animations: "disabled",
    caret: "hide",
    maxDiffPixelRatio: 0.005,
    ...opcoes,
  });
}

test.describe("regressão visual", () => {
  test.skip(process.platform !== "linux", "imagens de referência geradas em Linux");
  test.use({ baseURL: ORIGEM, deviceScaleFactor: 1, colorScheme: "light" });

  for (const [nome, url] of PUBLICAS) {
    test(`público ${nome} (desktop)`, async ({ page }) => {
      await page.setViewportSize({ width: 1366, height: 800 });
      await preparar(page);
      await page.goto(url);
      await capturar(page, `${nome}-desktop`, { fullPage: true });
    });
    test(`público ${nome} (celular)`, async ({ page }) => {
      await page.setViewportSize({ width: 390, height: 844 });
      await preparar(page);
      await page.goto(url);
      await capturar(page, `${nome}-celular`, { fullPage: true });
    });
  }

  for (const [nome, url] of ADMIN) {
    test(`admin ${nome}`, async ({ page }) => {
      await page.setViewportSize({ width: 1440, height: 900 });
      await preparar(page);
      await page.goto(url);
      await capturar(page, nome, {});
    });
  }
});
