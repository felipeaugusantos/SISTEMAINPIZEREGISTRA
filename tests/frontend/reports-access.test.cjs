const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { chromium } = require('playwright');
const { expect } = require('@playwright/test');

const baseURL = 'http://reports.test';
const web = path.resolve(__dirname, '../../app/web');
const user = { nome: 'Operadora de teste', perfil: 'operador', permissoes: ['crm.view'], organizacao: { nome: 'Escritório teste' } };

async function fixture(page, answers) {
  let requestCount = 0;
  await page.route('**/*', async route => {
    const { origin, pathname } = new URL(route.request().url());
    if (origin !== baseURL) return route.abort();
    if (pathname.startsWith('/static/')) {
      const file = path.join(web, pathname);
      return fs.existsSync(file) ? route.fulfill({ path: file }) : route.fulfill({ status: 404, body: '' });
    }
    if (pathname === '/v1/auth/me') {
      const answer = answers[requestCount++];
      const result = typeof answer === 'function' ? await answer() : answer;
      if (result === 'offline') return route.abort('internetdisconnected');
      if (typeof result === 'number') return route.fulfill({ status: result, json: {} });
      if (!result) return route.fulfill({ status: 500, json: { detail: 'Consulta duplicada' } });
      return route.fulfill({ json: result });
    }
    if (pathname === '/admin/relatorios') return route.fulfill({ path: path.join(web, 'admin-relatorios.html') });
    if (pathname === '/login') return route.fulfill({ contentType: 'text/html', body: '<h1>Entrar</h1>' });
    return route.fulfill({ json: { items: [], novidades: [], total: 0 } });
  });
  return () => requestCount;
}

async function onlyCrm(page) {
  await expect(page.locator('.report-card:visible')).toHaveCount(1);
  await expect(page.getByRole('link', { name: 'Abrir CRM e produtividade' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Abrir Leads e pesquisas' })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'DRE, caixa e lucratividade' })).toHaveCount(0);
}

test('Relatórios mantém cartões e links ocultos até a sessão e faz uma só consulta de acesso', async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    let release;
    const pending = new Promise(resolve => { release = resolve; });
    const count = await fixture(page, [() => pending]);
    await page.goto(baseURL + '/admin/relatorios');
    await expect(page.locator('#reports-access-message')).toHaveText('Carregando relatórios…');
    await expect(page.locator('#reports-grid')).toHaveAttribute('aria-busy', 'true');
    await expect(page.locator('.report-card:visible')).toHaveCount(0);
    release(user);
    await onlyCrm(page);
    await expect(page.locator('#reports-grid')).toHaveAttribute('aria-busy', 'false');
    assert.equal(count(), 1);
  } finally { await browser.close(); }
});

test('Relatórios trata 503 e queda de rede sem redirecionar e compartilha a recuperação com o cabeçalho', async () => {
  const browser = await chromium.launch();
  try {
    for (const failure of [503, 'offline']) {
      const page = await browser.newPage();
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      const count = await fixture(page, [failure, user]);
      await page.goto(baseURL + '/admin/relatorios');
      await expect(page.locator('#reports-access-message')).toHaveText('Não foi possível carregar os relatórios. Tente novamente.');
      await expect(page.locator('.report-card:visible')).toHaveCount(0);
      await expect(page).toHaveURL(baseURL + '/admin/relatorios');
      await page.getByRole('button', { name: 'Tentar novamente' }).click();
      await onlyCrm(page);
      await expect(page.locator('#admin-current-user')).toContainText('Operadora de teste');
      await expect(page.locator('#reports-priority-title')).toBeFocused();
      await expect(page.getByRole('button', { name: 'Tentar novamente' })).toHaveCount(0);
      assert.equal(count(), 2);
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally { await browser.close(); }
});

test('Relatórios redireciona ao login se a sessão de fato expirou, inclusive após nova tentativa', async () => {
  const browser = await chromium.launch();
  try {
    for (const answers of [[401], [503, 401]]) {
      const page = await browser.newPage();
      const count = await fixture(page, answers);
      await page.goto(baseURL + '/admin/relatorios');
      if (answers.length > 1) await page.getByRole('button', { name: 'Tentar novamente' }).click();
      await expect(page).toHaveURL(baseURL + '/login');
      assert.equal(count(), answers.length);
      await page.close();
    }
  } finally { await browser.close(); }
});

test('Relatórios usa as permissões efetivas do plano mesmo para administrador', async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    const count = await fixture(page, [{
      ...user,
      perfil: 'administrador',
      permissoes: ['crm.view', 'leads.view', 'finance.view'],
      permissoes_efetivas: ['crm.view'],
    }]);
    await page.goto(baseURL + '/admin/relatorios');
    await onlyCrm(page);
    assert.equal(count(), 1);
  } finally { await browser.close(); }
});

test('Relatórios mantém os cartões indisponíveis para perfil que não pode consultá-los', async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    const count = await fixture(page, [{ ...user, permissoes: [] }]);
    await page.goto(baseURL + '/admin/relatorios');
    await expect(page.locator('#reports-access-message')).toHaveText('Nenhum relatório está disponível para o seu perfil.');
    await expect(page.locator('.report-card:visible')).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Tentar novamente' })).toHaveCount(0);
    assert.equal(count(), 1);
  } finally { await browser.close(); }
});
