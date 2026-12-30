import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.observabilidade import (
    _emails_rejeitados_24h,
    _erros_por_versao,
    _latencia_por_endpoint,
    _recursos_host,
    desligar_flag_imediatamente,
    obter_observabilidade,
    painel_tecnico,
    religar_flag,
)
from app.auth import hash_token, obter_usuario_atual
from app.database import get_session
from app.main import app
from app.models import EventoAuditoria, EventoOperacional, FeatureFlag, RpiImportacao, RpiSyncEstado, VersaoSistema
from tests.conftest import FakeResult, FakeSession, auth_override, usuario_teste

# --- Achado FASE6-4 da auditoria (04/09/2026): dead-letter queue visível e
# tratável no painel admin (antes só existia a contagem em status_fila). ---


@pytest.fixture(autouse=True)
def _limpar_overrides() -> None:
    yield
    app.dependency_overrides.clear()


def _override_session(session: FakeSession):
    async def _gen():
        yield session

    return _gen


async def test_observabilidade_respeita_agenda_rpi_com_heartbeat_ativo(monkeypatch):
    agora = datetime.now(UTC)
    estado = RpiSyncEstado(
        id=1, status="atualizado", ultima_rpi_oficial=2912,
        ultima_verificacao_em=agora - timedelta(days=3),
        proxima_verificacao_em=agora + timedelta(days=4), heartbeat_em=agora,
    )
    ultima = RpiImportacao(
        numero_rpi=2912, tipo="marca", status_integridade="ok", anomalias=[],
        importado_em=agora - timedelta(days=3),
    )
    session = FakeSession([
        FakeResult(), FakeResult(scalar=1), FakeResult(scalar=1024),
        FakeResult(scalar=ultima), FakeResult(), FakeResult(scalar=0),
        FakeResult(itens=[(0, 0, 0.0)]), FakeResult(scalar=agora),
    ], objetos_get=[estado])

    async def fila_ok():
        return {"status": "ok"}

    monkeypatch.setattr("app.api.observabilidade.status_fila", fila_ok)
    resposta = await obter_observabilidade(session, replace(usuario_teste(), superadmin=True))
    assert resposta["rpi"]["status"] == "ok"
    assert resposta["rpi"]["idade_horas"] > 70
    assert resposta["rpi"]["motivos"] == []


def _sessao_tech(
    *resultados: FakeResult, perfil: str = "administrador", superadmin: bool = True
) -> FakeSession:
    session = FakeSession(list(resultados))
    # Com production.view concedida, para a recusa não vir só da permissão.
    usuario = replace(usuario_teste(perfil=perfil, permissoes={"production.view"}), superadmin=superadmin)
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[get_session] = _override_session(session)
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    return session


# A fila de falhas é uma só para todos os clientes e o kill-switch de feature
# flag vale para todas as organizações: só o superadmin da plataforma.
ROTAS_DA_PLATAFORMA = [
    ("get", "/v1/admin/fila/falhas"),
    ("post", "/v1/admin/fila/falhas/job-1/reprocessar"),
    ("delete", "/v1/admin/fila/falhas/job-1"),
    ("post", "/v1/admin/feature-flags/flag-x/desligar"),
    ("post", "/v1/admin/feature-flags/flag-x/religar"),
]


@pytest.mark.parametrize(("metodo", "rota"), ROTAS_DA_PLATAFORMA)
@pytest.mark.parametrize("perfil", ["administrador", "tech", "operador"])
def test_fila_e_kill_switch_sao_exclusivos_do_superadmin(
    monkeypatch: pytest.MonkeyPatch, metodo: str, rota: str, perfil: str
) -> None:
    chamadas: list[str] = []

    async def _nao_deveria(*args, **kwargs):
        chamadas.append("fila")
        return []

    for nome in ("listar_falhas", "reprocessar_falha", "descartar_falha"):
        monkeypatch.setattr(f"app.api.observabilidade.{nome}", _nao_deveria)
    flag = FeatureFlag(id=1, codigo="flag-x", nome="Flag", ativo=rota.endswith("desligar"))
    session = _sessao_tech(FakeResult(scalar=flag), perfil=perfil, superadmin=False)

    resposta = TestClient(app).request(metodo.upper(), rota, headers={"X-CSRF-Token": "csrf-teste"})

    assert resposta.status_code == 403
    assert chamadas == []
    assert session.commits == 0


async def _falhas_falsas(*, limite: int = 50, deslocamento: int = 0) -> list[dict]:
    return [{"id": "job-1", "tipo": "prospeccao.enriquecer_prospect", "tentativas": 3, "_bruto": "..."}]


def test_listar_fila_falhas_remove_campo_interno(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.observabilidade.listar_falhas", _falhas_falsas)
    _sessao_tech()

    resposta = TestClient(app).get("/v1/admin/fila/falhas")

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["itens"][0]["id"] == "job-1"
    assert "_bruto" not in corpo["itens"][0]


def test_reprocessar_fila_falha_inexistente_retorna_404(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _nao_encontrado(job_id: str) -> bool:
        return False

    monkeypatch.setattr("app.api.observabilidade.reprocessar_falha", _nao_encontrado)
    _sessao_tech()

    resposta = TestClient(app).post(
        "/v1/admin/fila/falhas/job-1/reprocessar", headers={"X-CSRF-Token": "csrf-teste"}
    )

    assert resposta.status_code == 404


def test_reprocessar_fila_falha_sucesso_audita_e_comita(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _encontrado(job_id: str) -> bool:
        return True

    monkeypatch.setattr("app.api.observabilidade.reprocessar_falha", _encontrado)
    session = _sessao_tech()

    resposta = TestClient(app).post(
        "/v1/admin/fila/falhas/job-1/reprocessar", headers={"X-CSRF-Token": "csrf-teste"}
    )

    assert resposta.status_code == 200
    assert resposta.json() == {"reprocessado": True}
    assert session.commits == 1


def test_descartar_fila_falha_sucesso(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _encontrado(job_id: str) -> bool:
        return True

    monkeypatch.setattr("app.api.observabilidade.descartar_falha", _encontrado)
    session = _sessao_tech()

    resposta = TestClient(app).delete(
        "/v1/admin/fila/falhas/job-1", headers={"X-CSRF-Token": "csrf-teste"}
    )

    assert resposta.status_code == 200
    assert resposta.json() == {"descartado": True}
    assert session.commits == 1


# --- Achado de uma auditoria sistemática (08/09/2026, mesmo padrão do
# achado de EnvioCadenciaEmail): EventoOperacional so era exposto de forma
# agregada (contagens/medias) -- nenhum endpoint listava os eventos
# individuais para investigar um erro especifico. ---


def test_listar_eventos_operacionais_devolve_itens_formatados() -> None:
    evento = EventoOperacional(
        id=1,
        componente="api",
        operacao="POST /v1/admin/carteira",
        request_id="req-123",
        sucesso=False,
        duracao_ms=42,
        status_http=500,
        codigo_erro="ValueError",
        detalhes={"mensagem": "algo deu errado"},
        criado_em=datetime(2026, 9, 8, tzinfo=UTC),
    )
    _sessao_tech(FakeResult(scalar=1), FakeResult(itens=[evento]))

    resposta = TestClient(app).get("/v1/admin/observabilidade/eventos")

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["total"] == 1
    assert corpo["itens"][0]["codigo_erro"] == "ValueError"
    assert corpo["itens"][0]["detalhes"] == {"mensagem": "algo deu errado"}


def test_listar_eventos_operacionais_exige_acesso_tech() -> None:
    session = FakeSession([])
    usuario = usuario_teste(perfil="operador")
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[get_session] = _override_session(session)
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)

    resposta = TestClient(app).get("/v1/admin/observabilidade/eventos")

    assert resposta.status_code == 403


# --- Fase 7: painel técnico de observabilidade e rollback. Critério de
# aceite: a equipe identifica rapidamente uma regressão e consegue limitar
# seu impacto. ---


def _versao_publicada(**kwargs: object) -> VersaoSistema:
    base = dict(
        id=1,
        versao="1.0.90",
        titulo="Fase 5",
        tipo_atualizacao="funcionalidade",
        modulos_afetados=["producao"],
        implantada_em=datetime.now(UTC) - timedelta(hours=2),
        commit_sha="a" * 40,
        migration_revision="p42d8f6r286",
        evidencias_testes=[{"resultado": "aprovado"}],
        status="publicada",
        publicado_por="tech@zeregistra.com",
    )
    base.update(kwargs)
    return VersaoSistema(**base)


def test_erros_por_versao_usa_janela_entre_implantacoes() -> None:
    v2 = _versao_publicada(id=2, versao="1.0.91", implantada_em=datetime.now(UTC) - timedelta(hours=1))
    v1 = _versao_publicada(id=1, versao="1.0.90", implantada_em=datetime.now(UTC) - timedelta(hours=5))
    session = FakeSession(
        [
            FakeResult(itens=[v2, v1]),
            FakeResult(itens=[(100, 5)]),  # janela da v2 (mais recente): 100 requisicoes, 5 erros
            FakeResult(itens=[(40, 0)]),  # janela da v1: 40 requisicoes, 0 erros
        ]
    )

    resultado = asyncio.run(_erros_por_versao(session))

    assert resultado[0]["versao"] == "1.0.91"
    assert resultado[0]["requisicoes"] == 100
    assert resultado[0]["erros"] == 5
    assert resultado[0]["taxa_erro"] == 0.05
    assert resultado[1]["versao"] == "1.0.90"
    assert resultado[1]["taxa_erro"] == 0.0  # 40 requisicoes, 0 erros


def test_erros_por_versao_sem_requisicoes_nao_divide_por_zero() -> None:
    v1 = _versao_publicada(id=1, versao="1.0.90")
    session = FakeSession([FakeResult(itens=[v1]), FakeResult(itens=[(0, 0)])])

    resultado = asyncio.run(_erros_por_versao(session))

    assert resultado[0]["requisicoes"] == 0
    assert resultado[0]["taxa_erro"] is None


def test_latencia_por_endpoint_devolve_campos_formatados() -> None:
    session = FakeSession(
        [
            FakeResult(
                itens=[
                    ("api", "GET /v1/admin/relatorios/pesado", 20, 850.333, 4200.0, 5100, 1),
                ]
            ),
        ]
    )

    resultado = asyncio.run(_latencia_por_endpoint(session))

    assert resultado[0]["componente"] == "api"
    assert resultado[0]["operacao"] == "GET /v1/admin/relatorios/pesado"
    assert resultado[0]["requisicoes"] == 20
    assert resultado[0]["duracao_media_ms"] == 850.3
    assert resultado[0]["duracao_p95_ms"] == 4200.0
    assert resultado[0]["duracao_max_ms"] == 5100
    assert resultado[0]["erros"] == 1


def test_latencia_por_endpoint_sem_dados_devolve_lista_vazia() -> None:
    session = FakeSession([FakeResult(itens=[])])

    resultado = asyncio.run(_latencia_por_endpoint(session))

    assert resultado == []


def test_recursos_host_devolve_disco_sempre_e_nao_quebra_fora_do_linux() -> None:
    resultado = _recursos_host()

    assert resultado["disco"]["total_bytes"] > 0
    assert resultado["disco"]["usado_bytes"] >= 0
    assert 0 <= resultado["disco"]["percentual_uso"] <= 100
    assert resultado["cpu"]["nucleos"] >= 1
    # cpu.carga_* e memoria.* só existem em Linux (leitura de /proc) -- em
    # qualquer outro SO (ex.: rodando os testes localmente no Windows) o
    # painel deve mostrar "—" em vez de quebrar.
    assert set(resultado["cpu"]) == {"carga_1min", "carga_5min", "carga_15min", "nucleos"}
    assert set(resultado["memoria"]) == {"total_bytes", "disponivel_bytes", "percentual_uso"}


def test_recursos_host_nao_quebra_quando_so_nao_disponibiliza_getloadavg(monkeypatch) -> None:
    monkeypatch.delattr("app.api.observabilidade.os.getloadavg", raising=False)

    resultado = _recursos_host()

    assert resultado["cpu"]["carga_1min"] is None
    assert resultado["cpu"]["carga_5min"] is None
    assert resultado["cpu"]["carga_15min"] is None


def test_emails_rejeitados_24h_agrupa_por_operacao() -> None:
    ultima_em = datetime.now(UTC) - timedelta(hours=1)
    session = FakeSession([FakeResult(itens=[("recuperacao_senha", 3, ultima_em)])])

    resultado = asyncio.run(_emails_rejeitados_24h(session))

    assert resultado[0]["operacao"] == "recuperacao_senha"
    assert resultado[0]["quantidade"] == 3
    assert resultado[0]["ultima_em"] == ultima_em


def test_emails_rejeitados_24h_sem_dados_devolve_lista_vazia() -> None:
    session = FakeSession([FakeResult(itens=[])])

    resultado = asyncio.run(_emails_rejeitados_24h(session))

    assert resultado == []


def test_desligar_flag_imediatamente_corta_para_todas_as_organizacoes() -> None:
    flag = FeatureFlag(id=1, codigo="nova-busca", nome="Nova busca", ativo=True)
    session = FakeSession([FakeResult(scalar=flag)])

    resposta = asyncio.run(desligar_flag_imediatamente("nova-busca", session, usuario_teste(perfil="tech")))

    assert resposta == {"codigo": "nova-busca", "ativo": False, "ja_estava_desligada": False}
    assert flag.ativo is False
    evento = next(obj for obj in session.adicionados if isinstance(obj, EventoAuditoria))
    assert evento.acao == "FLAG_DESLIGAR"
    assert session.commits == 1


def test_desligar_flag_ja_desligada_nao_audita_de_novo() -> None:
    flag = FeatureFlag(id=1, codigo="nova-busca", nome="Nova busca", ativo=False)
    session = FakeSession([FakeResult(scalar=flag)])

    resposta = asyncio.run(desligar_flag_imediatamente("nova-busca", session, usuario_teste(perfil="tech")))

    assert resposta == {"codigo": "nova-busca", "ativo": False, "ja_estava_desligada": True}
    assert session.commits == 0
    assert session.adicionados == []


def test_desligar_flag_inexistente_devolve_404() -> None:
    session = FakeSession([FakeResult(scalar=None)])

    with pytest.raises(HTTPException) as erro:
        asyncio.run(desligar_flag_imediatamente("nao-existe", session, usuario_teste(perfil="tech")))

    assert erro.value.status_code == 404


def test_religar_flag_reativa_e_audita() -> None:
    flag = FeatureFlag(id=1, codigo="nova-busca", nome="Nova busca", ativo=False)
    session = FakeSession([FakeResult(scalar=flag)])

    resposta = asyncio.run(religar_flag("nova-busca", session, usuario_teste(perfil="tech")))

    assert resposta == {"codigo": "nova-busca", "ativo": True, "ja_estava_ligada": False}
    assert flag.ativo is True
    evento = next(obj for obj in session.adicionados if isinstance(obj, EventoAuditoria))
    assert evento.acao == "FLAG_RELIGAR"
    assert session.commits == 1


def test_religar_flag_ja_ligada_nao_audita_de_novo() -> None:
    flag = FeatureFlag(id=1, codigo="nova-busca", nome="Nova busca", ativo=True)
    session = FakeSession([FakeResult(scalar=flag)])

    resposta = asyncio.run(religar_flag("nova-busca", session, usuario_teste(perfil="tech")))

    assert resposta == {"codigo": "nova-busca", "ativo": True, "ja_estava_ligada": True}
    assert session.commits == 0


def test_painel_tecnico_com_dados_vazios_nao_quebra() -> None:
    session = FakeSession(
        [
            FakeResult(scalar=None),  # heartbeat do worker
            FakeResult(itens=[]),  # feature flags ativas
            FakeResult(scalar=None),  # ultimo deploy
            FakeResult(scalar=None),  # migration atual
            FakeResult(itens=[]),  # versoes publicadas (erros_por_versao)
            FakeResult(itens=[]),  # latencia_por_endpoint
            FakeResult(itens=[]),  # emails_rejeitados
        ],
        objetos_get=[None],  # RpiSyncEstado
    )

    resposta = asyncio.run(painel_tecnico(session, usuario_teste(perfil="tech")))

    assert resposta["processos"]["worker"]["status"] == "indisponivel"
    assert resposta["processos"]["rpi_sync"]["status"] == "indisponivel"
    assert resposta["feature_flags_ativas"] == []
    # perfil tech sem superadmin: lista cross-tenant não é enviada
    assert resposta["organizacoes_afetadas"] is None
    assert resposta["erros_por_versao"] == []
    assert resposta["latencia_por_endpoint"] == []
    assert resposta["ultimo_deploy"] is None
    assert resposta["recursos_host"]["disco"]["total_bytes"] > 0
    assert resposta["emails_rejeitados"] == []


def test_painel_tecnico_superadmin_recebe_organizacoes_afetadas() -> None:
    session = FakeSession(
        [
            FakeResult(scalar=None),  # heartbeat do worker
            FakeResult(itens=[]),  # feature flags ativas
            FakeResult(itens=[(1, "Escritório A", "flag-x", 3), (1, "Escritório A", "flag-y", 2), (2, "Escritório B", "flag-x", 9)]),
            FakeResult(scalar=None),  # ultimo deploy
            FakeResult(scalar=None),  # migration atual
            FakeResult(itens=[]),  # versoes publicadas (erros_por_versao)
            FakeResult(itens=[]),  # latencia_por_endpoint
            FakeResult(itens=[]),  # emails_rejeitados
        ],
        objetos_get=[None],  # RpiSyncEstado
    )
    superadmin = replace(usuario_teste(perfil="administrador"), superadmin=True)

    resposta = asyncio.run(painel_tecnico(session, superadmin))

    afetadas = resposta["organizacoes_afetadas"]
    assert [item["organizacao_nome"] for item in afetadas] == ["Escritório B", "Escritório A"]
    assert afetadas[1]["eventos"] == 5
    assert afetadas[1]["flags"] == [{"codigo": "flag-x", "eventos": 3}, {"codigo": "flag-y", "eventos": 2}]


def test_painel_tecnico_administrador_comum_nao_recebe_organizacoes_afetadas() -> None:
    session = FakeSession(
        [
            FakeResult(scalar=None),  # heartbeat do worker
            FakeResult(itens=[]),  # feature flags ativas
            FakeResult(scalar=None),  # ultimo deploy
            FakeResult(scalar=None),  # migration atual
            FakeResult(itens=[]),  # versoes publicadas (erros_por_versao)
            FakeResult(itens=[]),  # latencia_por_endpoint
            FakeResult(itens=[]),  # emails_rejeitados
        ],
        objetos_get=[None],  # RpiSyncEstado
    )

    resposta = asyncio.run(painel_tecnico(session, usuario_teste(perfil="administrador")))

    assert resposta["organizacoes_afetadas"] is None


def test_series_operacionais_preenche_horas_sem_trafego() -> None:
    from app.api.observabilidade import series_operacionais

    hora_atual = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    session = FakeSession(
        [
            FakeResult(
                itens=[
                    (hora_atual - timedelta(hours=2), 10, 3, 120.04, 480.0),
                    (hora_atual, 4, 0, 80.0, 95.5),
                ]
            )
        ]
    )

    resposta = asyncio.run(series_operacionais(session, usuario_teste(perfil="tech"), horas=4))

    pontos = resposta["pontos"]
    assert resposta["horas"] == 4
    assert [p["requisicoes"] for p in pontos] == [0, 10, 0, 4]
    assert [p["erros"] for p in pontos] == [0, 3, 0, 0]
    assert pontos[1]["latencia_media_ms"] == 120.0
    assert pontos[1]["latencia_p95_ms"] == 480.0
    assert pontos[0]["latencia_media_ms"] == 0.0


def test_series_operacionais_exige_acesso_tech() -> None:
    from app.api.observabilidade import series_operacionais

    with pytest.raises(HTTPException) as erro:
        asyncio.run(series_operacionais(FakeSession([]), usuario_teste(perfil="operador"), horas=24))
    assert erro.value.status_code == 403
