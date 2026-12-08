// Entrega 1 (plano de correções 17/11/2026): R01 responsividade, R02
// destino dos atalhos de WhatsApp, R03 avisos compactos em todo o painel,
// R04 fila de exclusões recolhida, R05 clareza de filtros e contagens.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const web = path.resolve(__dirname, '../../app/web');
const read = file => fs.readFileSync(path.join(web, file), 'utf8');

const TELEFONES = {
  1: '16982050534',          // nacional 11 dígitos -> prefixa 55
  2: '(16) 3205-0534',       // nacional 10 dígitos -> prefixa 55
  3: '+55 16 98205-0534',    // já internacional BR -> mantém
  4: '+1 415 555 0100',      // internacional -> mantém, sem 55
  5: '1234',                 // ambíguo -> bloqueia
  6: '',                     // vazio -> sem atalho
};
const research = id => ({ id: `r${id}`, marca: `Marca ${id}`, criado_em: '2026-11-15T12:00:00Z', atividade: 'café', risco_nivel: 'alto', risco_pontuacao: 87 });
const lead = id => ({ id, nome: `Contato ${id}`, empresa: `Empresa ${id}`, status: 'novo', pesquisas: [research(id)], total_pesquisas: 1,
  criado_em: '2026-11-15T12:00:00Z', responsavel_nome: 'Operador Teste', proxima_acao_em: '2026-01-01T12:00:00Z', ultimo_contato_em: null,
  telefone: TELEFONES[id] || '', email: `c${id}@example.com`, tags: [] });

const AGORA = new Date('2026-11-17T12:00:00Z');
const release = (id, classificacao, implantada_em, estado = {}) => ({
  id, versao: `1.0.${id}`, titulo: `Versão ${id}`, impacto_usuario: `Impacto ${id}`, classificacao, implantada_em, estado,
  leitura_obrigatoria: ['critica', 'correcao'].includes(classificacao), pode_adiar: classificacao !== 'critica',
  modulos_afetados: [], evidencias: { aprovadas: 1, falharam: 0, ignoradas: 0 }, problema: '', correcao: '',
});
const releases = [
  release(1, 'melhoria', '2026-10-15T12:00:00Z'),
  release(2, 'critica', '2026-11-12T12:00:00Z', { adiada_ate: '2026-11-20T12:00:00Z' }),
  release(3, 'critica', '2026-11-14T12:00:00Z'),
  release(4, 'critica', '2026-11-16T12:00:00Z', { confirmada_em: '2026-11-16T14:00:00Z' }),
  release(5, 'funcionalidade', '2026-11-15T12:00:00Z'),
  release(6, 'correcao', '2026-11-16T12:00:00Z', { adiada_ate: '2026-11-20T12:00:00Z' }),
  release(7, 'melhoria', '2026-11-18T12:00:00Z'),
];

async function fixture(page, { shell = false, exclusoes = 0, novidades = releases } = {}) {
  page.setDefaultTimeout(7000);
  const errors = [], requests = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const req = route.request(), u = new URL(req.url()), p = u.pathname;
    requests.push({ path: p, query: u.searchParams, method: req.method(), body: req.postData() });
    if (p.startsWith('/static/')) return route.fulfill({ path: path.join(web, p) });
    if (p.startsWith('/admin/')) {
      const file = p === '/admin/atualizacoes' ? 'admin-atualizacoes.html'
        : p.startsWith('/admin/configuracao/') ? 'admin-regras-automaticas.html'
        : p.startsWith('/admin/analises/') ? 'admin-analise.html'
        : p.startsWith('/admin/consulta') ? 'admin-consulta.html' : 'admin-leads.html';
      let html = read(file);
      if (!shell) html = html.replace(/<script[^>]*src="\/static\/admin-shell.js[^>]*><\/script>/g, '');
      return route.fulfill({ contentType: 'text/html', body: html });
    }
    let data = { itens: [], contatos: [], total: 0, deslocamento: 0, tem_mais: false };
    if (p === '/v1/auth/me') data = { id: 7, nome: 'Teste', perfil: 'operador', permissoes: ['leads.view', 'leads.manage'], organizacao: { id: 1 } };
    if (p === '/v1/admin/leads') {
      const size = Number(u.searchParams.get('limite')) || 50;
      data = { itens: Array.from({ length: Math.min(size, 6) }, (_, i) => lead(i + 1)), total: 6, total_global: 6,
        pesquisas_total: 6, deslocamento: 0, por_status: {}, acoes: { gerenciar: true, arquivar: true, excluir_pesquisa: exclusoes > 0 }, tem_mais: false };
    }
    if (/\/v1\/admin\/leads\/\d+$/.test(p)) data = lead(Number(p.split('/').pop()));
    if (p.endsWith('/contatos')) data = { contatos: [], total: 0 };
    if (p === '/v1/admin/exclusoes-pesquisas') data = { itens: Array.from({ length: exclusoes }, (_, i) => ({ id: `sol${i + 1}`, pesquisa_marca: `Marca ${i + 1}`, status_solicitacao: 'pendente', criado_em: '2026-11-15T12:00:00Z', solicitante_nome: 'Op', motivo: 'duplicada' })), total: exclusoes };
    if (p === '/v1/admin/atualizacoes') data = { versao_implantada: '1.0.5', novidades };
    if (p.includes('/analises/')) data = { pesquisa: { id: 'r1', marca: 'Marca 1' }, permissoes: {}, relatorio_completo: {}, workflow: { state: 'PENDING_REVIEW', history: [] }, usuario: {} };
    if (p.endsWith('/classes-nice')) data = [];
    await route.fulfill({ json: data });
  });
  return { errors, requests };
}
async function browserTest(fn) { const browser = await chromium.launch(); try { await fn(browser); } finally { await browser.close(); } }

test('R02: destinos de WhatsApp validados; país incerto exige confirmação explícita', { timeout: 30000 }, async () => browserTest(async browser => {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const f = await fixture(page);
  await page.goto('http://operations.test/admin/pesquisas');
  await page.locator('#leads-list tr').first().waitFor();
  // Com DDI explícito (+55 ou internacional): link direto com destino visível.
  assert.equal(await page.locator('tr[data-lead-id="3"] a[data-wa-destino]').getAttribute('href'), 'https://wa.me/5516982050534');
  assert.equal(await page.locator('tr[data-lead-id="4"] a[data-wa-destino]').getAttribute('href'), 'https://wa.me/14155550100');
  assert.equal(await page.locator('tr[data-lead-id="3"] a[data-wa-destino]').getAttribute('aria-label'), 'Abrir WhatsApp para +55 (16) 98205-0534');
  // Nacional 10/11 dígitos sem DDI: país incerto, abre só após confirmação explícita.
  assert.equal(await page.locator('tr[data-lead-id="1"] a[data-wa-destino]').count(), 0);
  assert.equal(await page.locator('tr[data-lead-id="1"] a[data-wa-sugestao]').getAttribute('href'), 'https://wa.me/5516982050534');
  assert.equal(await page.locator('tr[data-lead-id="2"] a[data-wa-sugestao]').getAttribute('href'), 'https://wa.me/551632050534');
  // Formato ambíguo: sem link, botão pede revisão e orienta o operador.
  assert.equal(await page.locator('tr[data-lead-id="5"] a[data-wa-destino]').count(), 0);
  assert.equal(await page.locator('tr[data-lead-id="5"] a[data-wa-sugestao]').count(), 0);
  await page.locator('tr[data-lead-id="5"] [data-wa-invalido]').click();
  await page.waitForFunction(() => document.querySelector('#admin-message').textContent.includes('formato não reconhecido'));
  // Vazio: nenhum controle de WhatsApp.
  assert.equal(await page.locator('tr[data-lead-id="6"] a[data-wa-destino]').count(), 0);
  assert.equal(await page.locator('tr[data-lead-id="6"] [data-wa-invalido]').count(), 0);
  // O destino completo é confirmado antes de abrir; cancelar não navega.
  let aviso = '';
  page.on('dialog', async dialog => { aviso = dialog.message(); await dialog.dismiss(); });
  await page.locator('tr[data-lead-id="1"] a[data-wa-sugestao]').click();
  assert.match(aviso, /código do país/);
  assert.match(aviso, /\+55 \(16\) 98205-0534/);
  await page.locator('tr[data-lead-id="3"] a[data-wa-destino]').click();
  assert.match(aviso, /Abrir conversa no WhatsApp com \+55 \(16\) 98205-0534/);
  assert.deepEqual(f.errors, []);
}));

test('R01 390px: status legível, ações principais visíveis e secundárias no menu', { timeout: 30000 }, async () => browserTest(async browser => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const f = await fixture(page);
  await page.goto('http://operations.test/admin/pesquisas');
  await page.locator('#leads-list tr').first().waitFor();
  const row = page.locator('tr[data-research-id="r1"]');
  const statusWidth = await row.locator('.lead-status').evaluate(el => el.getBoundingClientRect().width);
  assert.ok(statusWidth >= 120, `seletor de status com ${statusWidth}px (mínimo 120)`);
  assert.ok(await row.locator('a[href*="/admin/analises/"]').isVisible());
  assert.ok(await row.locator('.view-lead').isVisible());
  assert.ok(!(await row.locator('.register-attendance').isVisible()));
  await row.locator('.lead-actions-toggle').click();
  assert.ok(await row.locator('.register-attendance').isVisible());
  assert.equal(await row.locator('.lead-actions-toggle').getAttribute('aria-expanded'), 'true');
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  assert.deepEqual(f.errors, []);
}));

test('R01 820px: funil e ações cabem na própria célula', { timeout: 30000 }, async () => browserTest(async browser => {
  const page = await browser.newPage({ viewport: { width: 820, height: 1000 } });
  const f = await fixture(page);
  await page.goto('http://operations.test/admin/pesquisas');
  await page.locator('#leads-list tr').first().waitFor();
  for (const sel of ['tr[data-research-id="r1"]', 'tr[data-research-id="r2"]']) {
    const row = page.locator(sel);
    const funil = await row.locator('.fase-mini').evaluate(el => { const r = el.getBoundingClientRect(); const td = el.closest('td').getBoundingClientRect(); return { dir: r.right, tdDir: td.right }; });
    assert.ok(funil.dir <= funil.tdDir + 1, `funil invade a célula vizinha (${JSON.stringify(funil)})`);
    const acoes = await row.locator('.lead-row-actions').evaluate(el => { const r = el.getBoundingClientRect(); const td = el.closest('td').getBoundingClientRect(); return { dir: r.right, tdDir: td.right }; });
    assert.ok(acoes.dir <= acoes.tdDir + 1, `ações invadem a célula vizinha (${JSON.stringify(acoes)})`);
  }
  assert.deepEqual(f.errors, []);
}));

test('R03: painel desktop e móvel mostram uma crítica por vez, ordenam e preservam as restantes', { timeout: 45000 }, async () => browserTest(async browser => {
  for (const [width, pathname] of [[1440, '/admin/pesquisas'], [320, '/admin/configuracao/regras-automaticas']]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    const f = await fixture(page, { shell: true });
    await page.clock.setFixedTime(AGORA);
    await page.goto('http://operations.test' + pathname);
    const banner = page.locator('#admin-atualizacoes-banner');
    await banner.waitFor();
    assert.equal(await banner.locator('.admin-aviso-item').count(), 1);
    assert.match(await banner.locator('h2').innerText(), /Atualização crítica.*1\.0\.3/);
    assert.equal(await banner.locator('.admin-avisos-resumo').innerText(), '2 avisos críticos pendentes');
    assert.equal(await banner.getByRole('link', { name: 'Ver Central de Atualizações' }).getAttribute('href'), '/admin/atualizacoes');
    assert.equal(await banner.getByRole('button', { name: /adiar|lembrar/i }).count(), 0);
    assert.equal(f.requests.some(r => r.method === 'POST' && /atualizacoes/.test(r.path)), false);
    assert.ok(await banner.evaluate(el => el.getBoundingClientRect().right <= innerWidth
      && el.querySelector('button').getBoundingClientRect().right <= innerWidth));
    await banner.getByRole('button', { name: 'Confirmar leitura' }).focus();
    await page.keyboard.press('Enter');
    await banner.locator('[data-atualizacao-id="2"]').waitFor();
    assert.equal(await banner.locator('.admin-avisos-resumo').innerText(), '1 aviso crítico pendente');
    assert.equal(await banner.locator('h2').evaluate(el => document.activeElement === el), true);
    await banner.getByRole('button', { name: 'Confirmar leitura' }).click();
    await banner.locator('.admin-aviso-recente').waitFor();
    assert.match(await banner.innerText(), /Nova atualização na plataforma · 1\.0\.5/);
    assert.equal(await banner.getByRole('button').count(), 0);
    assert.ok(!(await banner.innerText()).includes('1.0.6'), 'versão adiada não volta antes da data');
    const confirms = f.requests.filter(r => r.method === 'POST' && r.path.endsWith('/confirmar-leitura'));
    assert.deepEqual(confirms.map(r => [r.path, JSON.parse(r.body)]), [
      ['/v1/admin/atualizacoes/3/confirmar-leitura', { confirmar: true }],
      ['/v1/admin/atualizacoes/2/confirmar-leitura', { confirmar: true }],
    ]);
    assert.deepEqual(f.errors, []);
    await page.close();
  }
}));

test('R03: sem novidades recentes não há faixa; Central mantém histórico, confirmação e adiamento', { timeout: 30000 }, async () => browserTest(async browser => {
  const page = await browser.newPage();
  const f = await fixture(page, { shell: true, novidades: [releases[0], releases[3]] });
  await page.clock.setFixedTime(AGORA);
  const response = page.waitForResponse(r => r.url().endsWith('/v1/admin/atualizacoes'));
  await page.goto('http://operations.test/admin/pesquisas');
  await response;
  await page.waitForFunction(() => !document.querySelector('#admin-current-user').textContent.includes('Carregando'));
  assert.equal(await page.locator('#admin-atualizacoes-banner').count(), 0);
  const anteriores = f.requests.filter(r => r.path === '/v1/admin/atualizacoes').length;
  await page.goto('http://operations.test/admin/atualizacoes');
  const rotina = page.locator('[data-update-id="1"]');
  await rotina.waitFor();
  assert.equal(await page.locator('#admin-atualizacoes-banner').count(), 0);
  assert.equal(f.requests.filter(r => r.path === '/v1/admin/atualizacoes').length, anteriores + 1);
  assert.ok(await rotina.getByRole('button', { name: 'Confirmar leitura' }).isVisible());
  assert.ok(await rotina.getByRole('button', { name: 'Adiar aviso' }).isVisible());
  await rotina.getByRole('button', { name: 'Adiar aviso' }).click();
  await page.waitForFunction(() => document.querySelector('#updates-message').textContent.includes('Aviso adiado'));
  assert.ok(f.requests.some(r => r.path.endsWith('/atualizacoes/1/adiar') && JSON.parse(r.body).dias === 7));
  assert.deepEqual(f.errors, []);
}));

test('R04/R05: fila de exclusões recolhida e contrato de filtros/contagem explícito', { timeout: 30000 }, async () => browserTest(async browser => {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const f = await fixture(page, { exclusoes: 2 });
  await page.goto('http://operations.test/admin/pesquisas');
  await page.locator('#leads-list tr').first().waitFor();
  // A fila de exclusões carrega em paralelo à lista de contatos; esperar a
  // contagem real evita ler o "0 pendentes" estático do HTML (flake do CI).
  await page.waitForFunction(() => document.querySelector('#deletion-request-count').textContent.includes('2 pendentes'));
  assert.ok(await page.locator('#deletion-requests').isVisible());
  assert.match(await page.locator('#deletion-request-count').innerText(), /2 pendentes/);
  assert.ok(!(await page.locator('#deletion-requests-body').isVisible()));
  await page.locator('#deletion-requests-toggle').click();
  assert.ok(await page.locator('#deletion-requests-body').isVisible());
  assert.match(await page.locator('label:has(#lead-risk-filter) span').innerText(), /Contatos com pesquisa de risco/);
  assert.match(await page.locator('label:has(#lead-date-start) span').innerText(), /Contato criado desde/);
  assert.match(await page.locator('#lead-sort option[value=recentes]').innerText(), /Criação do contato \(mais recentes\)/);
  assert.match(await page.locator('#lead-page-summary').innerText(), /1–6 de 6 contatos · 6 linhas de pesquisa exibidas/);
  assert.deepEqual(f.errors, []);
}));
