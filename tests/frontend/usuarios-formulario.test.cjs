const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

const origin = 'http://usuarios-formulario.test';
const web = path.resolve(__dirname, '../../app/web');
const usuario = (id, nome) => ({
  id, nome, usuario: `teste${id}`, email: `teste${id}@exemplo.test`, cargo: '', perfil: 'operador',
  ativo: true, sessoes_ativas: 0, permissoes: [], bloqueado_ate: null,
});
const dados = {
  '/v1/auth/me': { nome: 'Equipe de teste', perfil: 'administrador', permissoes_efetivas: ['users.view', 'users.manage'] },
  '/v1/admin/usuarios': {
    usuarios: [usuario(1, 'Primeira Pessoa'), usuario(2, 'Segunda Pessoa')],
    usuario_atual_id: 9, permissoes: [], perfis: { operador: [] },
  },
};

test('erro de campo de um usuário não bloqueia o formulário do próximo', async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    await page.route('**/*', route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.origin !== origin) return route.abort();
      const p = url.pathname;
      if (p.startsWith('/static/')) return route.fulfill({ path: path.join(web, p) });
      if (request.method() === 'PATCH') {
        return route.fulfill({ status: 422, json: { detail: [{ loc: ['body', 'nome'], msg: 'curto demais' }] } });
      }
      if (p.startsWith('/v1/')) return route.fulfill({ json: dados[p] || { itens: [], novidades: [], total: 0 } });
      return route.fulfill({ path: path.join(web, 'admin-usuarios.html') });
    });
    await page.goto(`${origin}/admin/usuarios`);

    await page.click('[data-edit="1"]');
    await page.fill('#user-form [name="nome"]', 'a');
    await page.click('#user-form [type="submit"]');
    await page.waitForFunction(() => document.querySelector('#user-form [name="nome"]').validationMessage);
    await page.click('#user-form header [data-close]');
    await page.click('[data-edit="2"]');

    assert.equal(await page.$eval('#user-form', form => form.checkValidity()), true);
  } finally {
    await browser.close();
  }
});
