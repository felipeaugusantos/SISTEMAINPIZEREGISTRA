const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const web = path.resolve(__dirname, '../../app/web');
const screens = { '/admin': 'admin.html', '/admin/atualizacoes': 'admin-atualizacoes.html', '/admin/relatorios': 'admin-relatorios.html', '/admin/pesquisas': 'admin-leads.html', '/admin/prospeccao': 'admin-prospeccao.html', '/admin/consulta': 'admin-consulta.html', '/admin/aprendizado': 'admin-aprendizado.html' };
const themeScreens = { '/admin/crm': 'admin-crm.html', '/admin/financeiro': 'admin-financeiro.html' };
async function fixture(page, user = { nome: 'Equipe de teste', perfil: 'administrador', permissoes: [] }, onNotifications = () => {}, onSession = route => route.fulfill({ json: user })) {
  await page.route('**/*', async route => {
    const p = new URL(route.request().url()).pathname;
    if (p.startsWith('/static/')) return route.fulfill({ path: path.join(web, p) });
    if (p === '/v1/auth/me') return onSession(route);
    if (p === '/v1/admin/notificacoes/rotinas') { onNotifications(); return route.fulfill({ json: { total: 3 } }); }
    if (p.startsWith('/v1/')) return route.fulfill({ json: { novidades: [] } });
    const file = screens[p] || themeScreens[p];
    if (!file) return route.fulfill({ status: 404, body: '' });
    const html = fs.readFileSync(path.join(web, file), 'utf8').replace(/<script\b[^>]*src="(?!\/static\/admin-shell\.js)[^"]*"[^>]*><\/script>/g, '');
    return route.fulfill({ contentType: 'text/html', body: html });
  });
}
const LOGO = '/static/assets/ze-registra-logo-tema-claro.png';
// Barra superior em 2 níveis (substitui a barra lateral). Nível 1: marca, busca, sino, perfil.
// Nível 2: departamentos. Em telas estreitas o nível 2 abre pelo botão de menu.
async function abrirNavegacao(page) {
  if (await page.locator('#btn-mobile-menu').isVisible()) await page.locator('#btn-mobile-menu').click();
}
test('cabeçalho em 2 níveis mantém marca, ações e departamentos em sete páginas e quatro larguras', async () => {
  const browser = await chromium.launch();
  try { for (const width of [1440, 1024, 820, 390]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } }); const errors = []; page.on('pageerror', e => errors.push(e.message)); await fixture(page);
    for (const url of Object.keys(screens)) {
      await page.goto('http://sidebar.test' + url);
      await page.waitForFunction(() => !document.querySelector('#admin-current-user').textContent.includes('Carregando'));
      const logo = page.locator('.zr-logo');
      assert.equal(await logo.getAttribute('src'), LOGO);
      const arte = await logo.evaluate(async el => { await el.decode(); const s = getComputedStyle(el), r = el.getBoundingClientRect(); return { fit: s.objectFit, filter: s.filter, height: Math.round(r.height), natural: el.naturalWidth }; });
      assert.equal(arte.fit, 'contain'); assert.equal(arte.filter, 'none'); assert.equal(arte.height, 36); assert.ok(arte.natural > 0);
      for (const id of ['#btn-global-search', '#btn-notifications', '#btn-user-profile']) assert.equal(await page.locator(id).isVisible(), true, `${id} em ${url} a ${width}px`);
      assert.equal(await page.getByRole('button', { name: 'Buscar ferramenta', exact: true }).count(), 1);
      await abrirNavegacao(page);
      assert.equal(await page.locator('#dept-nav').isVisible(), true);
      assert.equal(await page.locator('.zr-dept-item[data-dept="overview"] a').first().isVisible(), true);
      if (url !== '/admin/aprendizado') assert.equal(await page.locator('.zr-dept-item.is-active').count() >= 1, true, `aba ativa em ${url}`);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, `overflow horizontal em ${url} a ${width}px`);
      if (await page.locator('#btn-mobile-menu').isVisible()) await page.locator('#btn-mobile-menu').click();
    }
    assert.deepEqual(errors, []); await page.close();
  }} finally { await browser.close(); }
});
test('submenu abre por clique e fecha com Esc; busca Ctrl+K encontra e abre a ferramenta', async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } }); await fixture(page); await page.goto('http://sidebar.test/admin');
    await page.waitForFunction(() => !document.querySelector('#admin-current-user').textContent.includes('Carregando'));
    const item = page.locator('.zr-dept-item[data-dept="comercial"]');
    await item.locator('[data-submenu-toggle="comercial"]').click();
    assert.equal(await item.locator('[data-submenu-toggle="comercial"]').getAttribute('aria-expanded'), 'true');
    assert.equal(await item.locator('.zr-dept-menu a[href="/admin/pesquisas"]').isVisible(), true);
    await page.keyboard.press('Escape');
    assert.equal(await item.locator('.zr-dept-menu a[href="/admin/pesquisas"]').isVisible(), false);
    await page.keyboard.press('Control+k');
    assert.equal(await page.locator('#zr-search-dialog').evaluate(el => el.open), true);
    await page.locator('#zr-search-input').fill('conciliacao');
    assert.equal(await page.locator('#zr-search-results a').first().getAttribute('href'), '/admin/financeiro/conciliacao');
    await page.locator('#zr-search-input').fill('relat');
    assert.equal(await page.locator('#zr-search-results a').count(), 1);
    await page.keyboard.press('Enter');
    await page.waitForURL('http://sidebar.test/admin/relatorios');
  } finally { await browser.close(); }
});

test('sino acompanha dashboard.view e não consulta rotinas para Financeiro', async () => {
  const browser = await chromium.launch();
  try {
    for (const [perfil, permissoes, esperado] of [
      ['financeiro', ['finance.view'], false],
      ['operador', ['dashboard.view'], true],
    ]) {
      const page = await browser.newPage();
      let consultas = 0;
      await fixture(page, { nome: 'Equipe', perfil, permissoes }, () => consultas++);
      await page.goto('http://sidebar.test/admin');
      await page.waitForFunction(() => document.querySelector('#user-display-role').textContent !== 'Carregando…');
      assert.equal(await page.locator('#btn-notifications').isVisible(), esperado);
      if (perfil === 'financeiro') assert.equal(await page.locator('[data-section-id="production"]').getAttribute('href'), '/admin/producao/log-financeiro');
      if (esperado) await page.getByRole('link', { name: 'Notificações (3 pendentes)' }).waitFor();
      assert.equal(consultas, Number(esperado));
      await page.close();
    }
  } finally { await browser.close(); }
});

test('CRM segue crm.view no menu e na busca; perfil não mostra link de API desativada', async () => {
  const browser = await chromium.launch();
  try {
    for (const [permissao, esperado] of [['crm.view', true], ['leads.view', false]]) {
      const page = await browser.newPage();
      await fixture(page, { nome: 'Equipe', perfil: 'operador', permissoes: ['dashboard.view', permissao] });
      await page.goto('http://sidebar.test/admin');
      await page.waitForFunction(() => document.querySelector('#user-display-role').textContent !== 'Carregando…');
      assert.equal(await page.locator('#dept-nav a[href="/admin/crm"]').count(), Number(esperado));
      await page.locator('#btn-global-search').click();
      await page.locator('#zr-search-input').fill('CRM');
      assert.equal(await page.locator('#zr-search-results a[href="/admin/crm"]').count(), Number(esperado));
      await page.keyboard.press('Escape');
      await page.locator('#btn-user-profile').click();
      assert.equal(await page.locator('#zr-profile-menu a[href="/docs"]').count(), 0);
      await page.close();
    }
  } finally { await browser.close(); }
});

test('modo do painel acompanha navegação, recarga e abas no desktop e celular', async () => {
  const browser = await chromium.launch();
  try {
    for (const width of [1440, 320]) {
      const context = await browser.newContext({ viewport: { width, height: 900 } });
      const page = await context.newPage();
      await fixture(page);
      const base = 'http://sidebar.test';
      await page.goto(base + '/admin');
      const escuro = page.getByRole('button', { name: 'Mudar para o modo escuro' });
      await escuro.focus();
      await page.keyboard.press('Enter');
      const claro = page.getByRole('button', { name: 'Mudar para o modo claro' });
      await claro.waitFor();
      await page.waitForFunction(() => getComputedStyle(document.documentElement).colorScheme === 'dark');
      assert.equal(await page.locator('body').evaluate(el => getComputedStyle(el).backgroundColor), 'rgb(0, 46, 19)');
      assert.equal(await page.locator('.zr-logo').getAttribute('src'), '/static/assets/ze-registra-logo-tema-escuro.png');
      assert.equal(await page.locator('.zr-logo').evaluate(async img => { await img.decode(); return img.naturalWidth > 0; }), true);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
      await page.locator('#btn-global-search').click();
      await page.locator('#zr-search-input').fill('Financeiro');
      await page.locator('#zr-search-results').getByRole('link', { name: 'Financeiro', exact: true }).click();
      await page.waitForURL(base + '/admin/financeiro');
      await claro.waitFor();
      await page.waitForFunction(() => getComputedStyle(document.documentElement).colorScheme === 'dark');
      await page.locator('.finance-card').first().waitFor();
      assert.equal(await page.locator('.finance-card').first().evaluate(el => getComputedStyle(el).backgroundColor), 'rgb(10, 68, 35)');

      const outra = await context.newPage();
      await fixture(outra);
      await outra.goto(base + '/admin/crm');
      await outra.getByRole('button', { name: 'Mudar para o modo claro' }).waitFor();
      await outra.waitForFunction(() => getComputedStyle(document.documentElement).colorScheme === 'dark');
      assert.equal(await outra.locator('.crm-card').first().evaluate(el => getComputedStyle(el).backgroundColor), 'rgb(10, 68, 35)');

      await claro.click();
      await outra.getByRole('button', { name: 'Mudar para o modo escuro' }).waitFor();
      await page.reload();
      await escuro.waitFor();
      assert.equal(await page.locator('.zr-logo').getAttribute('src'), LOGO);
      assert.equal(await page.evaluate(() => localStorage.getItem('zr-panel-theme')), 'light');
      await context.close();
    }
  } finally { await browser.close(); }
});

test('menu Comercial e busca usam permissões do plano, inclusive para administrador', async () => {
  const browser = await chromium.launch();
  try {
    for (const perfil of ['operador', 'administrador', 'financeiro']) {
      const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
      await fixture(page, {
        nome: 'Equipe', perfil, permissoes: ['crm.view', 'leads.view', 'finance.view'],
        permissoes_efetivas: ['crm.view'],
        destino: '/admin/pesquisas',
        organizacao: { modulos: ['crm', 'leads', 'financeiro'] }, // O contrato do plano pode ter módulos extras.
      });
      await page.goto('http://sidebar.test/admin/crm');
      await page.locator('#dept-nav').waitFor();
      const comercial = page.locator('.zr-dept-item[data-dept="comercial"]');
      assert.equal(await comercial.locator(':scope > a').getAttribute('href'), null);
      assert.equal(await comercial.locator('a[href="/admin/consulta"], a[href="/admin/pesquisas"]').count(), 0);
      assert.equal(await page.locator('#dept-nav a[href="/admin/producao/log-financeiro"]').count(), 0);
      assert.equal(await page.locator('.zr-logo-link').getAttribute('href'), '/admin/crm');
      await comercial.locator('[data-submenu-toggle="comercial"]').click();
      assert.equal(await comercial.locator('a[href="/admin/crm"][aria-current="page"]').isVisible(), true);
      await page.keyboard.press('Escape');
      await page.locator('#btn-global-search').click();
      await page.locator('#zr-search-input').fill('Consulta de marcas');
      assert.equal(await page.locator('#zr-search-results a').count(), 0);
      await page.locator('#zr-search-input').fill('CRM');
      assert.equal(await page.locator('#zr-search-results a').getAttribute('href'), '/admin/crm');
      await page.close();
    }
  } finally { await browser.close(); }
});

test('sessão compartilha consulta, mantém menu indisponível no 503 e restaura ao tentar novamente', async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    let consultas = 0;
    let liberar;
    const primeira = new Promise(resolve => { liberar = resolve; });
    const user = { nome: 'Conta recuperada', perfil: 'operador', permissoes: ['crm.view'], permissoes_efetivas: ['crm.view'] };
    await fixture(page, user, () => {}, async route => {
      consultas++;
      if (consultas === 1) {
        await primeira;
        return route.fulfill({ status: 503, body: 'indisponível' });
      }
      return route.fulfill({ json: user });
    });
    await page.goto('http://sidebar.test/admin/crm', { waitUntil: 'domcontentloaded' });
    const resultado = page.evaluate(() => Promise.allSettled([ZRAdminSession.load(), ZRAdminSession.load()])
      .then(values => values.map(value => value.reason?.status)));
    assert.equal(await page.locator('#dept-nav').isVisible(), false);
    assert.equal(await page.locator('#btn-global-search').isDisabled(), true);
    await page.keyboard.press('Control+k');
    assert.equal(await page.locator('#zr-search-dialog').evaluate(el => el.open), false);
    liberar();
    assert.deepEqual(await resultado, [503, 503]);
    assert.equal(consultas, 1);
    assert.equal(page.url(), 'http://sidebar.test/admin/crm');
    await page.locator('#btn-user-profile').click();
    await page.getByRole('button', { name: 'Tentar novamente' }).waitFor();
    // Outro consumidor (Relatórios) pode iniciar a recuperação e atualizar todo o cabeçalho.
    assert.equal(await page.evaluate(async () => (await ZRAdminSession.load()).nome), user.nome);
    await page.locator('#dept-nav').waitFor();
    assert.equal(await page.locator('#user-display-name').textContent(), 'Conta');
    assert.match(await page.locator('#admin-current-user').textContent(), /^Conta recuperada/);
    assert.equal(await page.getByRole('button', { name: 'Tentar novamente' }).isVisible(), false);
    assert.equal(await page.evaluate(async () => (await ZRAdminSession.load()).nome), user.nome);
    assert.equal(consultas, 2);
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
});

test('somente sessão expirada redireciona para o login, inclusive depois de um 503', async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    let consultas = 0;
    await fixture(page, undefined, () => {}, route => route.fulfill({ status: ++consultas === 1 ? 503 : 401, json: {} }));
    await page.goto('http://sidebar.test/admin/crm');
    await page.locator('#btn-user-profile').click();
    await page.getByRole('button', { name: 'Tentar novamente' }).click();
    await page.waitForURL('http://sidebar.test/login');
    assert.equal(consultas, 2);
  } finally { await browser.close(); }
});
