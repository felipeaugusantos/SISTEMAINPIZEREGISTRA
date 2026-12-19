const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { expect } = require('@playwright/test');

const web = path.resolve(__dirname, '../../app/web');
const origin = 'http://notificacoes.test';

test('sino atualiza sem recarga; leitura individual e resolução são ações distintas', async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 830 } });
    let lida = false, resolvida = false;
    const actions = [];
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.route('**/*', async route => {
      const url = new URL(route.request().url());
      const p = url.pathname;
      if (url.origin !== origin) return route.abort();
      if (p.startsWith('/static/')) return route.fulfill({ path: path.join(web, p) });
      if (p === '/admin/notificacoes') {
        return route.fulfill({ contentType: 'text/html', body: fs.readFileSync(path.join(web, 'admin-notificacoes.html'), 'utf8') });
      }
      if (p === '/v1/auth/me') return route.fulfill({ json: { nome: 'Conta de teste', perfil: 'administrador', permissoes: [] } });
      if (p === '/v1/admin/atualizacoes') return route.fulfill({ json: { novidades: [] } });
      if (p === '/v1/admin/notificacoes/rotinas') return route.fulfill({ json: { total: lida ? 50 : 51, itens: [] } });
      if (p === '/v1/admin/notificacoes') {
        const dados = {
          fonte: 'sistema', severidade: 'aviso', url: '/admin/producao', criado_em: '2026-12-08T12:00:00Z',
        };
        const item = { ...dados, id: 1, titulo: 'Alerta da organização', mensagem: 'Fila aguardando revisão', lida, resolvida, pode_resolver: !resolvida, pode_alterar_leitura: !resolvida };
        const plataforma = { ...dados, id: 2, titulo: 'Alerta da plataforma', mensagem: 'Informe para revisão', lida: false, resolvida: false, pode_resolver: false };
        const itens = url.searchParams.get('todas') === 'true' || !lida ? [item, plataforma] : [plataforma];
        return route.fulfill({ json: { itens, total: lida ? 1 : 2, total_itens: itens.length } });
      }
      if (p === '/v1/admin/notificacoes/sistema/1/lida' && route.request().method() === 'POST') {
        actions.push('lida');
        lida = true;
        return route.fulfill({ json: { lida: true, resolvida: false } });
      }
      if (p === '/v1/admin/notificacoes/sistema/1/resolver' && route.request().method() === 'POST') {
        actions.push('resolver');
        resolvida = true;
        return route.fulfill({ json: { lida: true, resolvida: true } });
      }
      return route.fulfill({ json: {} });
    });

    await page.goto(origin + '/admin/notificacoes');
    const item = page.getByRole('listitem').filter({ hasText: 'Alerta da organização' });
    const plataforma = page.getByRole('listitem').filter({ hasText: 'Alerta da plataforma' });
    await expect(page.locator('#notifications-count')).toHaveText('51');
    await expect(plataforma.getByRole('button', { name: 'Resolver alerta' })).toHaveCount(0);
    await item.getByRole('button', { name: 'Marcar como lida', exact: true }).click();
    await expect(item).toHaveCount(0);
    await expect(page.locator('#notifications-count')).toHaveText('50');
    assert.deepEqual(actions, ['lida']);

    await page.locator('#notif-filter-todas').check();
    await expect(item).toContainText('Lida · Em aberto');
    const resolver = item.getByRole('button', { name: 'Resolver alerta' });
    page.once('dialog', dialog => dialog.dismiss());
    await resolver.click();
    assert.deepEqual(actions, ['lida']);
    page.once('dialog', dialog => dialog.accept());
    await resolver.click();
    await expect(item).toContainText('Resolvido');
    await expect(resolver).toHaveCount(0);
    await expect(item.getByRole('button', { name: 'Marcar como não lida' })).toHaveCount(0);
    await expect(page.locator('#notif-page-message')).toContainText('Alerta resolvido.');
    assert.deepEqual(actions, ['lida', 'resolver']);
    assert.deepEqual(errors, []);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  } finally {
    await browser.close();
  }
});
