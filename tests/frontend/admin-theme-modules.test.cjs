const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

const origin = 'http://painel-tema.test';
const web = path.resolve(__dirname, '../../app/web');
const telas = [
  ['/admin/operacao-juridica', 'admin-juridico.html', ['.legal-hero h1', '.legal-hero p:not(.eyebrow)', '#legal-engine-status']],
  ['/admin/prospeccao', 'admin-prospeccao.html', ['.prospeccao-hero h1', '.prospeccao-hero p:not(.eyebrow)', '.prospeccao-hero .help-trigger']],
  ['/admin/observabilidade', 'admin-observabilidade.html', ['#aba-geral[aria-selected="true"]']],
  ['/admin/financeiro/conciliacao', 'admin-financeiro-conciliacao.html', ['.upload-drop input[type="file"]']],
  ['/admin/configuracao/modelo-propostas', 'admin-modelo-propostas.html', ['.proposal-field-palette button']],
  ['/admin/configuracao/modelo-email-leads', 'admin-modelo-email-leads.html', ['.proposal-field-palette button']],
  ['/admin/assistente', 'admin-assistente.html', ['.assistente-msg-model p']],
];

function contraste(fg, bg) {
  const luminancia = cor => cor.match(/\d+/g).slice(0, 3).map(n => Number(n) / 255)
    .map(c => c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
    .reduce((soma, c, i) => soma + c * [0.2126, 0.7152, 0.0722][i], 0);
  const valores = [luminancia(fg), luminancia(bg)];
  return (Math.max(...valores) + 0.05) / (Math.min(...valores) + 0.05);
}

async function medir(locator) {
  return locator.first().evaluate(el => {
    let fundo = el;
    const gradientes = [];
    while (fundo) {
      const estilo = getComputedStyle(fundo);
      if (estilo.backgroundImage !== 'none') gradientes.push(estilo.backgroundImage);
      if (estilo.backgroundColor.startsWith('rgb(')) {
        return { fg: getComputedStyle(el).color, bg: estilo.backgroundColor, gradientes };
      }
      fundo = fundo.parentElement;
    }
    throw new Error('Superfície opaca não encontrada');
  });
}

test('contraste nos módulos legados preserva o verde e o modo claro', async () => {
  const browser = await chromium.launch();
  try {
    for (const width of [1366, 390]) {
      const page = await browser.newPage({ viewport: { width, height: 900 }, colorScheme: 'light' });
      await page.route('**/*', route => {
        const url = new URL(route.request().url());
        if (url.origin !== origin) return route.abort();
        const p = url.pathname;
        if (p.startsWith('/static/')) return route.fulfill({ path: path.join(web, p) });
        if (p === '/v1/auth/me') return route.fulfill({ json: { nome: 'Equipe de teste', perfil: 'administrador', permissoes: ['*'] } });
        if (p === '/v1/admin/assistente/perguntar') return route.fulfill({ json: { resposta: 'Resposta fictícia.' } });
        if (p.startsWith('/v1/')) return route.fulfill({ json: { itens: [], total: 0 } });
        const tela = telas.find(([rota]) => rota === p);
        return tela ? route.fulfill({ path: path.join(web, tela[1]) }) : route.fulfill({ status: 404 });
      });

      for (const [rota, , seletores] of telas) {
        await page.goto(origin + rota);
        await page.waitForFunction(() => !!document.querySelector('link[href*="admin-theme.css"]')?.sheet);
        await page.addStyleTag({ content: '*, *::before, *::after { transition: none !important; animation: none !important; }' });
        const alvos = [...seletores, ...(width === 1366 ? ['.zr-user-role'] : [])];
        const claro = await Promise.all(alvos.map(s => medir(page.locator(s))));
        await page.getByRole('button', { name: 'Mudar para o modo escuro' }).click();
        assert.equal(await page.locator('body').evaluate(el => getComputedStyle(el).backgroundColor), 'rgb(0, 46, 19)');

        if (rota === '/admin/assistente') {
          await page.locator('#assistente-input').fill('Pergunta fictícia');
          await page.locator('#assistente-form button[type="submit"]').click();
          await page.getByText('Resposta fictícia.', { exact: true }).waitFor();
        }
        for (const s of [...alvos, ...(rota === '/admin/assistente' ? ['.assistente-msg-user p', '.assistente-msg-model:last-child p'] : [])]) {
          const { fg, bg, gradientes } = await medir(page.locator(s));
          assert.deepEqual(gradientes, [], `${rota} ${s}: ainda tem gradiente`);
          assert.ok(contraste(fg, bg) >= 4.5, `${rota} ${s} (${width}px): ${fg} em ${bg}`);
        }

        await page.getByRole('button', { name: 'Mudar para o modo claro' }).click();
        assert.deepEqual(await Promise.all(alvos.map(s => medir(page.locator(s)))), claro, `${rota} mantém as cores claras`);
      }
      await page.close();
    }
  } finally {
    await browser.close();
  }
});
