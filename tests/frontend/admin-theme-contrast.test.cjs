const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

const origin = 'http://painel-tema.test';
const web = path.resolve(__dirname, '../../app/web');
const telas = [
  ['/admin', 'admin.html', '.rpi-metric-grid article span'],
  ['/admin/pesquisas', 'admin-leads.html', '#crm-title'],
  ['/admin/financeiro', 'admin-financeiro.html', '.finance-metrics small'],
  ['/admin/prospeccao', 'admin-prospeccao.html', '.prospeccao-metric span'],
  ['/admin/relatorios', 'admin-relatorios.html', '.report-link'],
  ['/admin/monitoramento', 'admin-monitoramento.html', '#monitoramento-metrics article small'],
  ['/admin/notificacoes', 'admin-notificacoes.html', '#notif-page-list li strong'],
];

const financeiro = {
  resumo: {
    receber_aberto: 1000, pagar_aberto: 600, recebido_mes: 120, pago_mes: 20,
    vencido: 40, parcelas_vencidas: 1, parcelas_hoje: 2, parcelas_7_dias: 3, vence_hoje: 100, vence_7_dias: 220,
  },
  itens: [], total: 0,
};

const dados = {
  '/v1/auth/me': { nome: 'Equipe de teste', perfil: 'administrador', permissoes: ['dashboard.view', 'finance.view'] },
  '/v1/admin/financeiro': financeiro,
  '/v1/admin/financeiro/referencias': { empresas: [], categorias: [], formas_pagamento: [], contas_contabeis: [] },
  '/v1/admin/monitoramento/resumo': { acoes: 4, usuarios_ativos: 1, organizacoes_ativas: 1, erros: 0 },
  '/v1/admin/monitoramento/serie': { pontos: [] },
  '/v1/admin/notificacoes': { itens: [{ id: 1, fonte: 'sistema', titulo: 'Aviso de teste', mensagem: 'Rotina de teste', resolvida: false, lida: true, pode_resolver: true }], total: 1 },
};

test('modo escuro mantém o verde e os textos legíveis em desktop e celular', async () => {
  const browser = await chromium.launch();
  try {
    for (const width of [1366, 390]) {
      const page = await browser.newPage({ viewport: { width, height: 900 }, colorScheme: 'light' });
      await page.route('**/*', route => {
        const url = new URL(route.request().url());
        if (url.origin !== origin) return route.abort();
        const p = url.pathname;
        if (p.startsWith('/static/')) return route.fulfill({ path: path.join(web, p) });
        if (p.startsWith('/v1/')) return route.fulfill({ json: dados[p] || { itens: [], novidades: [], total: 0 } });
        const file = telas.find(([url]) => url === p)?.[1];
        return file ? route.fulfill({ path: path.join(web, file) }) : route.fulfill({ status: 404 });
      });

      for (const [url, , seletor] of telas) {
        await page.goto(origin + url);
        // O detalhe da RPI começa recolhido; abre para continuar medindo o contraste do seu conteúdo.
        if (url === '/admin') await page.evaluate(() => { document.querySelector('#rpi-details').open = true; });
        const texto = page.locator(seletor).first();
        await texto.waitFor({ state: 'visible', timeout: 8000 });
        const medicao = () => texto.evaluate(el => {
          let fundo = el;
          while (getComputedStyle(fundo).backgroundColor === 'rgba(0, 0, 0, 0)') fundo = fundo.parentElement;
          const cores = [getComputedStyle(el).color, getComputedStyle(fundo).backgroundColor];
          const luminancias = cores.map(c => c.match(/\d+/g).slice(0, 3).map(n => +n / 255)
            .map(x => x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4)
            .reduce((l, x, i) => l + x * [0.2126, 0.7152, 0.0722][i], 0));
          return { cores, contraste: (Math.max(...luminancias) + 0.05) / (Math.min(...luminancias) + 0.05) };
        });
        const antes = await medicao();
        await page.getByRole('button', { name: 'Mudar para o modo escuro' }).click();
        await page.waitForFunction(() => getComputedStyle(document.body).backgroundColor === 'rgb(0, 46, 19)');
        const escuro = await medicao();
        assert.ok(escuro.contraste >= 4.5, `${url} em ${width}px: ${JSON.stringify(escuro)}`);

        await page.addScriptTag({ path: require.resolve('axe-core/axe.min.js') });
        const falhas = await page.evaluate(async () => {
          const { violations } = await axe.run('main', { runOnly: ['color-contrast'] });
          return violations.flatMap(x => x.nodes.map(n => [n.target, n.any[0]?.data]));
        });
        assert.deepEqual(falhas, [], `${url} em ${width}px: ${JSON.stringify(falhas)}`);

        if (url === '/admin/relatorios') {
          await texto.hover();
          await page.waitForFunction(() => getComputedStyle(document.querySelector('.report-link')).backgroundColor === 'rgb(18, 81, 44)');
          assert.ok((await medicao()).contraste >= 4.5, 'link de relatório com hover');
          await page.mouse.move(0, 0);
        }
        await page.getByRole('button', { name: 'Mudar para o modo claro' }).click();
        assert.deepEqual(await medicao(), antes, `${url} volta às mesmas cores no modo claro`);
      }
      await page.close();
    }
  } finally {
    await browser.close();
  }
});
