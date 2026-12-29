"""Acesso negado nas telas do painel mostra uma página, não o JSON da API."""

from fastapi.testclient import TestClient

from app.auth import obter_usuario_atual
from app.main import app
from tests.conftest import auth_override, usuario_teste


def _client_sem_permissao() -> TestClient:
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario_teste("operador", set()))
    return TestClient(app)


def test_tela_do_painel_sem_permissao_mostra_pagina_de_acesso_negado() -> None:
    client = _client_sem_permissao()
    try:
        for caminho in ("/admin", "/admin/usuarios"):
            response = client.get(caminho)
            assert response.status_code == 403
            assert response.headers["content-type"].startswith("text/html")
            assert "Acesso não autorizado" in response.text
            assert 'href="/login"' in response.text
    finally:
        app.dependency_overrides.pop(obter_usuario_atual, None)


def test_api_sem_permissao_continua_respondendo_json() -> None:
    client = _client_sem_permissao()
    try:
        response = client.get("/v1/admin/usuarios")
        assert response.status_code == 403
        assert response.json() == {"detail": "Acesso nao autorizado"}
    finally:
        app.dependency_overrides.pop(obter_usuario_atual, None)
