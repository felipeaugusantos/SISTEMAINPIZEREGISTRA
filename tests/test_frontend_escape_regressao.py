"""Regressão: dados vindos do servidor não podem entrar em innerHTML sem escape."""

from pathlib import Path

STATIC = Path("app/web/static")


def _ler(nome: str) -> str:
    return (STATIC / nome).read_text(encoding="utf-8")


def test_onboarding_escapa_nome_da_organizacao_e_chaves():
    js = _ler("admin-onboarding.js")
    assert "${x.nome}" not in js
    assert "${esc(x.nome)}" in js
    assert "<strong>${k}</strong>" not in js


def test_matriz_de_permissoes_escapa_catalogo():
    js = _ler("admin-usuarios.js")
    for bruto in ("${m}</span>", "${p.nome}", "${p.descricao}", 'value="${p.chave}"'):
        assert bruto not in js, bruto


def test_cartao_do_portal_escapa_mensagem_de_erro():
    js = _ler("lead-dialog.js")
    assert "<p>${mensagem}</p>" not in js
    assert "<p>${escapeHtml(mensagem)}</p>" in js
