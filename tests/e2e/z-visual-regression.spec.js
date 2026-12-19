// Regressão visual das telas principais (público + admin).
//
// Hermético: as páginas HTML e os assets saem do disco (app/web) e a API é
// simulada, então não depende de servidor, banco nem rede. O relógio é fixado
// e animações/fontes externas são neutralizadas para o resultado ser estável.
//
// As imagens de referência ficam em z-visual-regression.spec.js-snapshots/ e
// foram geradas pelo próprio runner da CI (Linux, sem a fonte Inter instalada,
// então o texto usa a fonte reserva do sistema). Rodar localmente em outra
// máquina produz renderização diferente e falha: nesse caso, use a CI como
// referência. Para atualizar depois de uma mudança visual intencional, baixe o
// artefato "playwright-report" da execução que falhou, copie os arquivos
// test-results/e2e/**/<nome>-actual.png para <nome>-chromium-linux.png nesta
// pasta de snapshots e faça o commit.
const { test, expect } = require("@playwright/test");
const { ORIGEM, PUBLICAS, ADMIN, preparar } = require("./helpers/hermetico");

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
