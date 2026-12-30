const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

const origin = 'http://portal-rotulos.test';
const web = path.resolve(__dirname, '../../app/web');

const dados = {
  '/v1/portal/me': { nome: 'Cliente de teste' },
  '/v1/portal/resumo': {
    cliente: { nome: 'Cliente de teste' },
    lead: { marca: 'MARCA EXEMPLO', fase: 'processo_inpi' },
    jornadas: [],
    propostas: [{ id: 1, numero: 'EX-1', status: 'visualizada' }],
    documentos: [{ id: 1, tipo: 'procuracao', status: 'aprovado', versao: 1 }],
    guias: [{ numero_gru: 'G-1', status: 'paga', vencimento: '2026-08-20' }],
    // Mesmos nomes de campo que /v1/portal/resumo devolve.
    pagamentos: [{ descricao: 'Honorários', status: 'parcial', valor: '900.00' }],
    parcelas: [{ descricao_lancamento: 'Honorários', numero: 1, vencimento: '2027-01-01', valor: '1450.50', status: 'atrasada' }],
  },
  '/v1/portal/prazos': { prazos: [{ tipo_descricao: 'Oposição', titulo: 'Prazo', status: 'em_andamento', vencimento_em: '2027-01-18T18:00:00Z' }] },
  '/v1/portal/mensagens': { mensagens: [] },
  '/v1/portal/processos': { processos: [{ numero: '1', titulo: 'M', etapa: 'Publicado', percentual: 40 }] },
  '/v1/portal/arquivos': { arquivos: [] },
  '/v1/portal/materiais-marca': { materiais: [] },
  '/v1/portal/chamados': { chamados: [] },
};

async function comPortal(verificar) {
  const browser = await chromium.launch(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {});
  try {
    const page = await browser.newPage();
    await page.route('**/*', route => {
      const p = new URL(route.request().url()).pathname;
      if (p.startsWith('/static/')) return route.fulfill({ path: path.join(web, p) });
      if (p.startsWith('/v1/')) return route.fulfill({ json: dados[p] || {} });
      return route.fulfill({ path: path.join(web, 'portal-cliente.html') });
    });
    await page.goto(`${origin}/portal`);
    await page.waitForSelector('#portal-prazos .portal-row');
    await page.waitForSelector('#portal-processos .rpi-progress');
    await verificar(page);
  } finally {
    await browser.close();
  }
}

const texto = async (page, seletor) => (await page.innerText(seletor)).replace(/\s+/g, ' ');

test('resumo e prazos mostram rótulos, datas e valores legíveis', async () => {
  await comPortal(async page => {
    const resumo = await texto(page, '#summary');
    for (const esperado of [
      'Fase: Processo no INPI', 'EX-1 · Visualizada', 'Procuração · Aprovado · v1', 'Status Paga',
      'Vencimento 20/08/2026', 'Status Pago em parte', 'Valor R$ 900,00', 'Vencimento 01/01/2027',
      'Valor R$ 1.450,50', 'Status Atrasada',
    ]) assert.ok(resumo.includes(esperado), `faltou "${esperado}" em: ${resumo}`);
    assert.ok((await texto(page, '#portal-prazos')).includes('Em andamento · vence 18/01/2027'));
  });
});

test('barra de progresso do processo acompanha o percentual', async () => {
  await comPortal(async page => {
    const fracao = await page.$eval('#portal-processos .rpi-progress i',
      barra => barra.getBoundingClientRect().width / barra.parentElement.getBoundingClientRect().width);
    assert.ok(Math.abs(fracao - 0.4) < 0.02, `barra em ${fracao}`);
  });
});
