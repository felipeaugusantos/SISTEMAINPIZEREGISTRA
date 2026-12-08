const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const web = path.resolve(__dirname, '../../app/web');
const templates = fs.readdirSync(web).filter(f => f.endsWith('.html') && fs.readFileSync(path.join(web, f), 'utf8').includes('/static/admin-shell.js'));
const main = fs.readFileSync(path.join(web, '../main.py'), 'utf8');
const routes = [...main.matchAll(/@app.get\(\s*"([^"]+)"[\s\S]*?return pagina_html\(web_dir \/ "([^"]+)", static_dir(?=\s*[,)])/g)]
  .filter(m => templates.includes(m[2])).map(m => [m[1].replace(/\{[^}]+\}/g, 'teste'), m[2]]);
async function fixture(page, marca, options = {}) {
  await page.route('**/*', async route => {
    const p = new URL(route.request().url()).pathname;
    if (p.startsWith('/static/')) return route.fulfill({ path: path.join(web, p) });
    if (p === '/v1/auth/me') {
      await options.beforeMe?.();
      return route.fulfill({ json: { nome: 'Equipe teste', perfil: 'administrador', permissoes: [], organizacao: { marca, slug: options.slug || 'outro-escritorio' } } });
    }
    if (p.endsWith('/marca.css')) return route.fulfill({ contentType: 'text/css', body: '' });
    if (p.startsWith('/v1/')) return route.fulfill({ json: { novidades: [] } });
    const file = routes.find(([url]) => url === p)?.[1];
    if (!file) return route.fulfill({ status: 404, body: p });
    // Exercise every real template and its CSS with only the shared shell JS.
    // Module API workflows are covered by their own existing suites.
    const html = fs.readFileSync(path.join(web, file), 'utf8').replace(/<script\b[^>]*src="(?!\/static\/admin-shell\.js)[^"]*"[^>]*><\/script>/g, '');
    return route.fulfill({ contentType: 'text/html', body: html });
  });
}
const LOGO = '/static/assets/ze-registra-logo-tema-claro.png';
// Cabeçalho em 2 níveis: a marca é a logo da barra superior (.zr-logo); o personagem
// oficial continua só no lançador do assistente flutuante.
async function artwork(page, expected = LOGO) {
  await page.waitForFunction(() => !document.querySelector('#admin-current-user').textContent.includes('Carregando'));
  const images = page.locator('.zr-logo, .assistente-widget-launcher img');
  const dedicated = await page.locator('body').getAttribute('data-admin-section') === 'assistente';
  assert.equal(await images.count(), dedicated ? 1 : 2, page.url());
  for (const img of await images.all()) {
    const state = await img.evaluate(async el => {
      await el.decode(); const s = getComputedStyle(el);
      return { src: el.getAttribute('src'), logo: el.classList.contains('zr-logo'), fit: s.objectFit, position: s.objectPosition, filter: s.filter, width: el.naturalWidth, height: el.naturalHeight };
    });
    assert.equal(state.src, state.logo ? expected : '/static/assets/personagem.png?v=1'); assert.equal(state.fit, 'contain');
    assert.equal(state.position, '50% 50%'); assert.equal(state.filter, 'none');
    assert.ok(state.width > 0 && state.height > 0);
  }
  if (!dedicated) assert.ok(await page.locator('.assistente-widget-launcher img').evaluate(el => {
    const r = el.getBoundingClientRect(), p = el.parentElement.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && r.left >= p.left && r.top >= p.top && r.right <= p.right && r.bottom <= p.bottom;
  }));
}
test('identidade compartilhada em todos os templates, rotas diretas e recarga', async () => {
  assert.deepEqual([...new Set(routes.map(r => r[1]))].sort(), templates.sort());
  const browser = await chromium.launch();
  try {
    for (const width of [1440, 390]) {
      const page = await browser.newPage({ viewport: { width, height: 900 } });
      const errors = []; page.on('pageerror', e => errors.push(e.message));
      await fixture(page);
      for (const [url] of routes) { await page.goto('http://brand.test' + url); await artwork(page); }
      await page.reload(); await artwork(page);
      await page.locator('.assistente-widget-launcher').click();
      assert.equal(await page.locator('.assistente-widget-panel').isVisible(), true);
      await artwork(page);
      assert.deepEqual(errors, []); await page.close();
    }
  } finally { await browser.close(); }
});
test('navegação entre módulos mantém a marca e o menu móvel funciona', async () => {
  const browser = await chromium.launch();
  try { for (const width of [1440, 390]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } }); await fixture(page);
    await page.goto('http://brand.test/admin');
    for (const url of ['/admin/atualizacoes','/admin/relatorios','/admin/pesquisas','/admin/prospeccao','/admin/consulta','/admin']) {
      if (width === 390) await page.locator('#btn-mobile-menu').click();
      const link = page.locator('.zr-dept-nav a[href="' + url + '"]').first();
      // Subitens ficam no submenu do departamento: abre antes de clicar.
      if (!(await link.isVisible())) await page.locator('.zr-dept-item:has(a[href="' + url + '"]) > [data-submenu-toggle]').first().click();
      await link.click();
      await page.waitForURL('http://brand.test' + url); await artwork(page);
    }
    await page.close();
  }} finally { await browser.close(); }
});
test('marca própria e fallback conservam comportamento e proporções', async () => {
  const browser = await chromium.launch();
  try { for (const caso of ['logo', 'quebrada', 'sem-logo']) {
    const page = await browser.newPage();
    const logoUrl = caso === 'logo' ? '/static/assets/logo-zeregistra.png' : caso === 'quebrada' ? '/missing.png' : null;
    await fixture(page, { propria: true, nome: 'Escritório teste', logo_url: logoUrl });
    await page.goto('http://brand.test/admin');
    await page.waitForFunction(() => !document.querySelector('#admin-current-user').textContent.includes('Carregando'));
    const logo = page.locator('.zr-logo'), nome = page.locator('.zr-brand-name');
    if (caso === 'sem-logo') {
      // Sem logo própria o nome do escritório precisa ficar visível no cabeçalho.
      assert.equal(await nome.isVisible(), true); assert.equal(await nome.textContent(), 'Escritório teste'); assert.equal(await logo.isVisible(), false);
    } else {
      const esperado = caso === 'quebrada' ? LOGO : logoUrl;
      await page.waitForFunction(src => { const el = document.querySelector('.zr-logo'); return new URL(el.src).pathname === src && el.complete && el.naturalWidth > 0; }, esperado);
      assert.equal(await logo.getAttribute('alt') === 'Escritório teste' || caso === 'quebrada', true);
      assert.equal(await logo.evaluate(el => getComputedStyle(el).objectFit), 'contain'); assert.equal(await nome.isVisible(), false);
    }
    assert.equal(await page.locator('.assistente-widget-launcher img').getAttribute('src'), '/static/assets/personagem.png?v=1');
    await page.close();
  }} finally { await browser.close(); }
});

test('marca tardia preserva a marca da plataforma e mantém personalização de outros escritórios', async () => {
  const browser = await chromium.launch();
  try { for (const width of [1440,390]) for (const [origin,slug,official] of [
    ['https://app.zeregistra.com.br','ze-registra',true],
    ['https://app.zeregistra.com.br','outro-escritorio',false],
    ['https://escritorio.test','ze-registra',false],
  ]) {
    const page=await browser.newPage({viewport:{width,height:900}});let release;
    const pending=new Promise(resolve=>{release=resolve;});
    const custom='/static/assets/logo-zeregistra.png';
    await fixture(page,{propria:true,nome:'Marca cadastrada',logo_url:custom},{slug,beforeMe:()=>pending});
    await page.goto(origin+'/admin');
    assert.equal(await page.locator('.zr-logo').getAttribute('src'),LOGO);
    await page.evaluate(()=>{window.brandChanges=[];new MutationObserver(ms=>ms.forEach(m=>window.brandChanges.push(m.target.getAttribute('src')))).observe(document.querySelector('.zr-logo'),{attributes:true,attributeFilter:['src']});});
    const response=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/auth/me');release();await response;
    await page.waitForFunction(()=>document.querySelector('#admin-current-user').textContent.includes('Equipe teste'));
    assert.equal(await page.locator('.zr-logo').getAttribute('src'),official?LOGO:custom);
    assert.equal(await page.locator('.assistente-widget-launcher img').getAttribute('src'),'/static/assets/personagem.png?v=1');
    if(official)assert.deepEqual(await page.evaluate(()=>window.brandChanges),[]);
    await page.close();
  }}finally{await browser.close();}
});
