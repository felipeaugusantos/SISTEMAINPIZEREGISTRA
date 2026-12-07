// Acessibilidade automática das telas principais (mesmo ambiente hermético do
// spec visual): contraste e regras WCAG 2.x A/AA via axe-core, e indicador de
// foco visível ao navegar por teclado.
const path = require("path");
const { test, expect } = require("@playwright/test");
const { ORIGEM, PUBLICAS, ADMIN, preparar } = require("./helpers/hermetico");

const AXE = path.join(path.dirname(require.resolve("axe-core")), "axe.min.js");
const PAGINAS = [...PUBLICAS, ...ADMIN];

test.use({ baseURL: ORIGEM, colorScheme: "light" });

async function abrir(page, url, largura) {
  await page.setViewportSize({ width: largura, height: 800 });
  await preparar(page);
  await page.goto(url);
  await page.waitForLoadState("networkidle");
}

for (const [nome, url] of PAGINAS) {
  test(`axe ${nome}: sem violações WCAG A/AA`, async ({ page }) => {
    await abrir(page, url, 1366);
    await page.addScriptTag({ path: AXE });
    const resultado = await page.evaluate(() => axe.run(document, { runOnly: ["wcag2a", "wcag2aa"] }));
    const resumo = resultado.violations.map(
      (v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(" | ")}`,
    );
    expect(resumo, `violações em ${nome}`).toEqual([]);
  });

  test(`foco visível ${nome}: cada item alcançado por Tab mostra indicador`, async ({ page }) => {
    await abrir(page, url, 1366);
    const semIndicador = [];
    for (let i = 0; i < 25; i += 1) {
      await page.keyboard.press("Tab");
      const info = await page.evaluate(() => {
        const el = document.activeElement;
        if (!el || el === document.body) return null;
        const s = getComputedStyle(el);
        const r = el.getBoundingClientRect();
        const visivel = r.width > 0 && r.height > 0 && s.visibility !== "hidden";
        const outline = s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0;
        const sombra = s.boxShadow !== "none";
        const rotulo = `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}${el.className && typeof el.className === "string" ? "." + el.className.trim().split(/\s+/)[0] : ""}`;
        return { visivel, ok: outline || sombra, rotulo };
      });
      if (info && info.visivel && !info.ok) semIndicador.push(info.rotulo);
    }
    expect(semIndicador, `sem indicador de foco em ${nome}`).toEqual([]);
  });
}
