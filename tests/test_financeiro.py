from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.api.financeiro import (
    STATUS_CLIENTE,
    GeracaoTitulosInput,
    _cancelar_comissao_da_parcela,
    _datas_geracao_titulos,
    _empresa_cliente,
    _filtros,
    _gerar_comissao_se_aplicavel,
    _mes_seguinte,
    _parcelar,
    _quantidade_geracao_titulos,
    _validar_parcelamento,
    pesquisar_empresas_financeiras,
)
from app.auth import hash_token, obter_usuario_atual
from app.database import get_session
from app.datas import hoje_brasil
from app.main import app
from app.models import (
    CategoriaFinanceira,
    ComissaoFinanceira,
    EmpresaCRM,
    FormaPagamentoFinanceira,
    LancamentoFinanceiro,
    Lead,
    ParcelaFinanceira,
    Processo,
    StatusLead,
    TipoProcesso,
    UsuarioOperacoes,
)
from app.permissions import PERMISSOES_FINANCEIRO, destino_inicial, permissoes_do_perfil
from app.plano_contas import CONTAS_PADRAO
from tests.conftest import FakeResult, FakeSession, auth_override, sessao_override, usuario_teste


async def test_pesquisar_empresas_financeiras_lista_somente_quando_solicitado() -> None:
    session = FakeSession(
        [
            FakeResult(scalar=2),
            FakeResult(itens=[EmpresaCRM(id=1, organizacao_id=1, nome="Alpha Ltda."), EmpresaCRM(id=2, organizacao_id=1, nome="Beta Ltda.")]),
        ]
    )
    resultado = await pesquisar_empresas_financeiras(
        session, usuario_teste("administrador", {"finance.view"}), busca="/", tipo="pagar", deslocamento=0
    )
    assert resultado["total"] == 2
    assert resultado["tem_mais"] is False
    assert resultado["itens"] == [{"id": 1, "nome": "Alpha Ltda."}, {"id": 2, "nome": "Beta Ltda."}]


def test_parcelamento_preserva_total_e_corre_datas() -> None:
    parcelas = _parcelar(Decimal("100.00"), 3)
    assert parcelas == [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")]
    assert sum(parcelas) == Decimal("100.00")
    assert _mes_seguinte(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert _mes_seguinte(date(2026, 1, 31), 2) == date(2026, 3, 31)


def test_geracao_titulos_suporta_valor_total_e_valor_por_titulo() -> None:
    total = GeracaoTitulosInput(
        tipo="pagar", descricao="Serviço", empresa_id=1, valor=Decimal("100"), modo_valor="total",
        quantidade_parcelas=3, primeiro_vencimento=date(2026, 1, 31), regra_vencimento="dia_fixo",
        dia_fixo=31, conta_contabil_id=1, chave_requisicao="a" * 24,
    )
    assert _quantidade_geracao_titulos(total) == 3
    assert _parcelar(total.valor, 3) == [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")]
    assert _datas_geracao_titulos(total, 3) == [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31)]

    por_titulo = GeracaoTitulosInput(
        tipo="receber", descricao="Honorários", empresa_id=1, valor=Decimal("150"), modo_valor="por_titulo",
        duracao_meses=1, primeiro_vencimento=date(2026, 9, 1), regra_vencimento="intervalo",
        intervalo_dias=15, conta_contabil_id=2, chave_requisicao="b" * 24,
    )
    assert _quantidade_geracao_titulos(por_titulo) == 2
    assert _datas_geracao_titulos(por_titulo, 2) == [date(2026, 9, 1), date(2026, 9, 16)]


def test_pagina_financeira_e_protegida_por_permissao() -> None:
    app.dependency_overrides[obter_usuario_atual] = auth_override(
        usuario_teste(perfil="operador", permissoes={"finance.view"})
    )
    try:
        with TestClient(app) as client:
            response = client.get("/admin/financeiro")
        assert response.status_code == 200
        assert "Controle contas a pagar e receber" in response.text
        assert "Novo lançamento" in response.text
        assert "admin-financeiro.css?v=20" in response.text
        assert "admin-financeiro.js?v=21" in response.text
        assert 'id="company-search-query"' in response.text
        assert 'placeholder="Digite o nome ou / para carregar a lista"' in response.text
        assert "financeiro-nav.js?v=2" in response.text
    finally:
        app.dependency_overrides.pop(obter_usuario_atual, None)


def test_submenus_de_contas_financeiras_usam_a_mesma_protecao() -> None:
    app.dependency_overrides[obter_usuario_atual] = auth_override(
        usuario_teste(perfil="financeiro", permissoes={"finance.view"})
    )
    try:
        with TestClient(app) as client:
            pagar = client.get("/admin/financeiro/contas-a-pagar")
            receber = client.get("/admin/financeiro/contas-a-receber")
        assert pagar.status_code == 200
        assert receber.status_code == 200
        assert "Contas a pagar" in pagar.text
        assert "Contas a receber" in receber.text
    finally:
        app.dependency_overrides.pop(obter_usuario_atual, None)


def test_tela_de_formas_de_pagamento_usa_permissao_financeira() -> None:
    app.dependency_overrides[obter_usuario_atual] = auth_override(
        usuario_teste(perfil="financeiro", permissoes={"finance.view"})
    )
    try:
        with TestClient(app) as client:
            response = client.get("/admin/financeiro/formas-pagamento")
        assert response.status_code == 200
        assert "Formas de pagamento" in response.text
        assert "Máximo de parcelas" in response.text
        assert "admin-financeiro-formas.js?v=2" in response.text
    finally:
        app.dependency_overrides.pop(obter_usuario_atual, None)


# --- Achado 04/09/2026: a FASE7 implementou plano de contas/DRE, lucratividade,
# comissoes, conciliacao bancaria e NFS-e so como API -- sem nenhuma tela no
# admin, o usuario nao tinha como acessar nada disso pelo sistema. ---


def test_telas_da_fase7_existem_e_sao_protegidas_por_permissao_financeira() -> None:
    paginas = [
        ("/admin/financeiro/plano-contas", "Plano de contas"),
        ("/admin/financeiro/lucratividade", "Lucratividade"),
        ("/admin/financeiro/comissoes", "Comissões"),
        ("/admin/financeiro/conciliacao", "Conciliação bancária"),
        ("/admin/financeiro/nfse", "NFS-e"),
        ("/admin/financeiro/fluxo-de-caixa", "Fluxo de caixa projetado"),
        ("/admin/financeiro/contas", "Contas e saldos"),
    ]
    app.dependency_overrides[obter_usuario_atual] = auth_override(
        usuario_teste(perfil="financeiro", permissoes={"finance.view"})
    )
    try:
        with TestClient(app) as client:
            for rota, titulo in paginas:
                resposta = client.get(rota)
                assert resposta.status_code == 200, rota
                assert titulo in resposta.text, rota
    finally:
        app.dependency_overrides.pop(obter_usuario_atual, None)

    app.dependency_overrides[obter_usuario_atual] = auth_override(
        usuario_teste(perfil="operador", permissoes=set())
    )
    try:
        with TestClient(app) as client:
            for rota, _titulo in paginas:
                resposta = client.get(rota, follow_redirects=False)
                assert resposta.status_code == 403, rota
    finally:
        app.dependency_overrides.pop(obter_usuario_atual, None)


def test_cadastro_de_empresa_financeira_fica_isolado_no_tenant() -> None:
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=None))
    usuario = usuario_teste("administrador", {"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/empresas",
            json={"nome": "Empresa Financeira Teste", "documento": "12345678000199"},
            headers={"X-CSRF-Token": "csrf-teste"},
        )
        assert resposta.status_code == 201
        assert resposta.json()["nome"] == "Empresa Financeira Teste"
    finally:
        app.dependency_overrides.clear()


def test_log_financeiro_e_exclusivo_dos_perfis_autorizados() -> None:
    for perfil in ("administrador", "tech", "ceo", "financeiro"):
        app.dependency_overrides[obter_usuario_atual] = auth_override(
            usuario_teste(perfil=perfil, permissoes={"finance.view"})
        )
        try:
            response = TestClient(app).get("/admin/producao/log-financeiro")
            assert response.status_code == 200
            assert "Log Financeiro" in response.text
            assert 'class="finance-log-table"' in response.text
        finally:
            app.dependency_overrides.clear()

    app.dependency_overrides[obter_usuario_atual] = auth_override(
        usuario_teste(perfil="operador", permissoes={"finance.view"})
    )
    try:
        response = TestClient(app).get("/admin/producao/log-financeiro", follow_redirects=False)
        assert response.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_forma_de_pagamento_limita_parcelamento() -> None:
    import pytest
    from fastapi import HTTPException

    cartao = FormaPagamentoFinanceira(
        nome="Cartão 10x",
        tipo="cartao_credito",
        permite_parcelamento=True,
        maximo_parcelas=10,
    )
    _validar_parcelamento(cartao, 10)
    with pytest.raises(HTTPException) as erro:
        _validar_parcelamento(cartao, 11)
    assert erro.value.status_code == 422
    assert "no máximo 10" in erro.value.detail


def test_perfil_comercial_so_visualiza_financeiro_sem_gerenciar_ou_aprovar() -> None:
    """Achado H9/P1 da auditoria de CRM/leads (10/09/2026): confirmado com o
    negócio que ninguém no perfil comercial de fato edita lançamentos
    financeiros -- finance.manage e finance.export foram removidas,
    mantendo só finance.view (contexto no atendimento)."""
    from app.permissions import permissoes_do_perfil

    permissoes = permissoes_do_perfil("comercial")
    assert "finance.view" in permissoes
    assert "finance.manage" not in permissoes
    assert "finance.export" not in permissoes
    assert "finance.approve" not in permissoes


def test_perfil_financeiro_tem_somente_o_modulo_financeiro() -> None:
    permissoes = permissoes_do_perfil("financeiro")
    assert permissoes == PERMISSOES_FINANCEIRO
    assert all(chave.startswith("finance.") for chave in permissoes)
    assert destino_inicial("financeiro", permissoes) == "/admin/financeiro"


def test_perfil_financeiro_nao_aceita_permissao_de_outro_modulo() -> None:
    import pytest
    from fastapi import HTTPException

    from app.api.usuarios import _validar

    with pytest.raises(HTTPException) as erro:
        _validar("financeiro", ["finance.view", "leads.view"])
    assert erro.value.status_code == 422


def test_cadastro_exibe_perfil_financeiro_com_matriz_restrita() -> None:
    from pathlib import Path

    script = Path("app/web/static/admin-usuarios.js").read_text(encoding="utf-8")
    assert 'financeiro=perfil==="financeiro"' in script
    assert 'p.chave.startsWith("finance.")' in script
    assert "Perfil restrito: acesso exclusivo" in script
    assert '["ceo","tech"]' in script
    assert "Somente o perfil Tech visualiza Execuções recentes" in script


def test_status_de_lead_que_formam_cliente_financeiro() -> None:
    assert STATUS_CLIENTE == {
        StatusLead.PROPOSTA_ENVIADA,
        StatusLead.CONVERTIDO,
    }
    assert StatusLead.EM_CONTATO not in STATUS_CLIENTE


def test_processo_monitorado_tambem_compõe_criterio_de_cliente() -> None:
    expressao = str(_empresa_cliente(usuario_teste()))
    assert "leads" in expressao
    assert "processos_monitorados" in expressao
    assert " OR " in expressao


def test_interface_financeira_padroniza_tipografia_e_estados() -> None:
    from pathlib import Path

    script = Path("app/web/static/admin-financeiro.js").read_text(encoding="utf-8")
    estilos = Path("app/web/static/admin-financeiro.css").read_text(encoding="utf-8")
    assert 'class="finance-summary"' in script
    assert 'cancelada:"Cancelada"' in script
    assert 'item.status==="cancelado"?"cancelada":p.status' in script
    assert ".finance-summary" in estilos
    assert ".installment-value" in estilos
    assert 'financeMode=location.pathname.endsWith("/contas-a-pagar")' in script
    assert "renderExecutive(data)" in script
    assert "Saldo projetado" in script
    assert "Agenda de vencimentos" in script
    assert 'method:editing?"PUT":"POST"' in script
    assert 'data-edit="${item.id}"' in script
    assert 'data-finance-tab="pagar"' in Path("app/web/admin-financeiro.html").read_text(encoding="utf-8")
    pagina = Path("app/web/admin-financeiro.html").read_text(encoding="utf-8")
    assert 'id="finance-executive"' in pagina
    assert 'id="finance-clear"' in pagina
    assert 'id="finance-back"' in pagina
    assert "← Voltar ao painel" in pagina
    assert 'document.querySelector("#finance-back").hidden=financeMode==="overview"' in script
    assert ".finance-executive" in estilos
    assert ".projected-balance" in estilos
    assert ".finance-list-heading" in estilos
    assert ".cancel-entry:hover" in estilos
    assert "background:#a83e2c" in estilos
    assert 'id="history-dialog"' in pagina
    assert 'data-history="${item.id}"' in script
    assert "/historico`" in script
    assert 'name="forma_pagamento_id"' in pagina
    assert ".finance-history-item" in estilos
    formas = Path("app/web/static/admin-financeiro-formas.js").read_text(encoding="utf-8")
    assert "/v1/admin/financeiro/formas-pagamento" in formas
    assert "permite_parcelamento" in formas
    shell = Path("app/web/static/admin-shell.js").read_text(encoding="utf-8")
    assert 'label: "Formas de pagamento"' in shell
    assert 'label: "Log Financeiro"' in shell
    assert 'profiles: ["administrador", "tech", "ceo", "financeiro"]' in shell
    assert 'data-submenu-toggle="${section.id}"' in shell
    assert 'label: "Contas a pagar"' in shell
    assert 'label: "Contas a receber"' in shell
    assert 'class="${section.parent ? "admin-nav-subitem ' in shell
    assert 'data-submenu-toggle="${section.id}"' in shell
    # Barra superior em 2 níveis: o submenu é suspenso (sem estado aberto persistido) e o
    # departamento ativo vem de "section.id === activeSection || filhos.some(...)".
    assert 'class="zr-dept-menu"' in shell
    assert "filhos.some(item => item.id === activeSection)" in shell


def _lancamento_teste(status_parcela: str = "aberta") -> LancamentoFinanceiro:
    lancamento = LancamentoFinanceiro(
        id=10,
        organizacao_id=1,
        tipo="pagar",
        descricao="Fornecedor de teste",
        competencia=date(2026, 8, 1),
        valor_total=Decimal("100.00"),
        status="parcial" if status_parcela == "paga" else "aberto",
        criado_por="admin",
    )
    lancamento.parcelas = [
        ParcelaFinanceira(
            id=20,
            organizacao_id=1,
            lancamento_id=10,
            numero=1,
            vencimento=date(2026, 8, 20),
            valor=Decimal("100.00"),
            valor_pago=Decimal("100.00") if status_parcela == "paga" else Decimal(0),
            status=status_parcela,
        )
    ]
    return lancamento


def test_edicao_de_conta_financeira_e_auditada() -> None:
    lancamento = _lancamento_teste()
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=lancamento), FakeResult(scalar=1))
    usuario = usuario_teste(perfil="financeiro", permissoes={"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    payload = {
        "descricao": "Fornecedor atualizado",
        "documento": "NF-10",
        "competencia": "2026-08-01",
        "valor_total": 125,
        "primeiro_vencimento": "2026-08-20",
        "quantidade_parcelas": 1,
        "empresa_id": None,
        "categoria_id": None,
        "conta_contabil_id": 1,
        "observacoes": "Conferido",
    }
    try:
        resposta = TestClient(app).put(
            "/v1/admin/financeiro/lancamentos/10",
            json=payload,
            headers={"X-CSRF-Token": "csrf-teste"},
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 200
    assert resposta.json()["status"] == "atualizado"
    assert lancamento.descricao == "Fornecedor atualizado"
    assert lancamento.valor_total == Decimal("125")
    assert lancamento.parcelas[0].valor == Decimal("125")


def test_edicao_nao_reparcela_conta_que_ja_tem_baixa() -> None:
    lancamento = _lancamento_teste("paga")
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=lancamento), FakeResult(scalar=1))
    usuario = usuario_teste(perfil="financeiro", permissoes={"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    payload = {
        "descricao": "Fornecedor de teste",
        "competencia": "2026-08-01",
        "valor_total": 200,
        "primeiro_vencimento": "2026-08-20",
        "quantidade_parcelas": 1,
        "conta_contabil_id": 1,
    }
    try:
        resposta = TestClient(app).put(
            "/v1/admin/financeiro/lancamentos/10",
            json=payload,
            headers={"X-CSRF-Token": "csrf-teste"},
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 409
    assert "estorne primeiro" in resposta.json()["detail"]


# --- Achado FASE7-13/14 da auditoria (04/09/2026): plano de contas
# gerencial e DRE. ---


def test_criar_conta_plano_com_sucesso() -> None:
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=None))
    usuario = usuario_teste("administrador", {"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/plano-contas",
            json={"codigo": "3.1", "nome": "Honorários", "natureza": "receita", "grupo_dre": "receita_bruta"},
            headers={"X-CSRF-Token": "csrf-teste"},
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 201
    assert resposta.json()["codigo"] == "3.1"


def test_criar_conta_plano_com_codigo_duplicado_retorna_409() -> None:
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=1))
    usuario = usuario_teste("administrador", {"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/plano-contas",
            json={"codigo": "3.1", "nome": "Honorários", "natureza": "receita", "grupo_dre": "receita_bruta"},
            headers={"X-CSRF-Token": "csrf-teste"},
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 409


def test_seed_plano_contas_padrao_cria_todas_quando_vazio() -> None:
    app.dependency_overrides[get_session] = sessao_override(FakeResult(itens=[]))
    usuario = usuario_teste("administrador", {"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/plano-contas/seed-padrao", headers={"X-CSRF-Token": "csrf-teste"}
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 201
    assert resposta.json()["criadas"] == len(CONTAS_PADRAO)


def test_seed_plano_contas_padrao_pula_codigos_ja_existentes() -> None:
    codigo_ja_existente = CONTAS_PADRAO[0][0]
    app.dependency_overrides[get_session] = sessao_override(FakeResult(itens=[codigo_ja_existente]))
    usuario = usuario_teste("administrador", {"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/plano-contas/seed-padrao", headers={"X-CSRF-Token": "csrf-teste"}
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 201
    assert resposta.json()["criadas"] == len(CONTAS_PADRAO) - 1


def test_dre_agrega_por_grupo_e_calcula_resultado() -> None:
    app.dependency_overrides[get_session] = sessao_override(
        FakeResult(itens=[("receita_bruta", "receber", Decimal("1000")), ("custos_diretos", "pagar", Decimal("200"))]),
        FakeResult(scalar=Decimal("0")),
    )
    usuario = usuario_teste("administrador", {"finance.view"})
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).get(
            "/v1/admin/financeiro/dre?competencia_de=2026-01-01&competencia_ate=2026-01-31"
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["receita_bruta"] == "1000"
    assert corpo["lucro_bruto"] == "800"
    assert corpo["resultado_liquido"] == "800"


def test_dre_intervalo_invertido_retorna_422() -> None:
    app.dependency_overrides[get_session] = sessao_override()
    usuario = usuario_teste("administrador", {"finance.view"})
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).get(
            "/v1/admin/financeiro/dre?competencia_de=2026-02-01&competencia_ate=2026-01-01"
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 422


def test_dre_caixa_separa_realizado_de_saldo_em_aberto() -> None:
    app.dependency_overrides[get_session] = sessao_override(
        FakeResult(
            itens=[
                ("receber", Decimal("750"), Decimal("250")),
                ("pagar", Decimal("100"), Decimal("50")),
            ]
        )
    )
    usuario = usuario_teste("administrador", {"finance.view"})
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).get(
            "/v1/admin/financeiro/dre/caixa?data_de=2026-01-01&data_ate=2026-01-31"
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["recebido"] == "750"
    assert corpo["pago"] == "100"
    assert corpo["saldo_caixa"] == "650"
    assert corpo["a_receber_vencimentos"] == "250"
    assert corpo["a_pagar_vencimentos"] == "50"
    assert corpo["saldo_previsto_vencimentos"] == "200"
    assert "não representa previsão" in corpo["criterio"]["em_aberto"]


def test_dre_caixa_intervalo_invertido_retorna_422() -> None:
    app.dependency_overrides[get_session] = sessao_override()
    usuario = usuario_teste("administrador", {"finance.view"})
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).get(
            "/v1/admin/financeiro/dre/caixa?data_de=2026-02-01&data_ate=2026-01-01"
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 422


# --- Achado FASE7-8/9 da auditoria (04/09/2026): custo por processo e
# lucratividade por cliente/carteira. ---


def _processo(**kwargs: object) -> Processo:
    base: dict = {
        "id": 1,
        "numero": "923456789",
        "numero_normalizado": "923456789",
        "tipo": TipoProcesso.MARCA,
        "titulo": "Marca Teste",
    }
    base.update(kwargs)
    return Processo(**base)


def test_custo_processo_inexistente_retorna_404() -> None:
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=None))
    usuario = usuario_teste("administrador", {"finance.view"})
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).get("/v1/admin/financeiro/custo-processo/999")
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 404


def test_custo_processo_agrega_receita_e_custos() -> None:
    processo = _processo()
    app.dependency_overrides[get_session] = sessao_override(
        FakeResult(scalar=processo),
        FakeResult(scalar=Decimal("5000")),  # receita (lancamentos "receber")
        FakeResult(scalar=Decimal("1000")),  # custo_lancamentos ("pagar")
        FakeResult(scalar=Decimal("500")),  # custo_juridico
    )
    usuario = usuario_teste("administrador", {"finance.view"})
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).get("/v1/admin/financeiro/custo-processo/1")
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["receita"] == "5000"
    assert corpo["custo_total"] == "1500"
    assert corpo["margem"] == "3500"
    assert corpo["margem_pct"] == 0.7


def test_lucratividade_clientes_agrega_por_empresa_e_ordena_por_margem() -> None:
    app.dependency_overrides[get_session] = sessao_override(
        FakeResult(
            itens=[
                (1, "Cliente A", "receber", Decimal("10000")),
                (1, "Cliente A", "pagar", Decimal("8000")),
                (2, "Cliente B", "receber", Decimal("5000")),
                (2, "Cliente B", "pagar", Decimal("1000")),
            ]
        )
    )
    usuario = usuario_teste("administrador", {"finance.view"})
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).get(
            "/v1/admin/financeiro/lucratividade/clientes?competencia_de=2026-01-01&competencia_ate=2026-01-31"
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 200
    corpo = resposta.json()
    # Cliente B (margem 4000) deve vir antes de Cliente A (margem 2000).
    assert [c["nome"] for c in corpo["clientes"]] == ["Cliente B", "Cliente A"]
    assert corpo["carteira"]["receita"] == "15000"
    assert corpo["carteira"]["custo"] == "9000"
    assert corpo["carteira"]["margem"] == "6000"


def test_lucratividade_clientes_separa_competencia_de_caixa_e_inclui_cliente_so_com_movimento() -> None:
    app.dependency_overrides[get_session] = sessao_override(
        FakeResult(itens=[(1, "Cliente A", "receber", Decimal("1000"))]),
        FakeResult(
            itens=[
                (1, "Cliente A", "receber", Decimal("700"), Decimal("300")),
                (2, "Cliente B", "pagar", Decimal("100"), Decimal("50")),
            ]
        ),
    )
    usuario = usuario_teste("administrador", {"finance.view"})
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).get(
            "/v1/admin/financeiro/lucratividade/clientes?competencia_de=2026-01-01&competencia_ate=2026-01-31"
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 200
    corpo = resposta.json()
    por_nome = {item["nome"]: item for item in corpo["clientes"]}
    assert por_nome["Cliente A"]["receita"] == "1000"
    assert por_nome["Cliente A"]["recebido_periodo"] == "700"
    assert por_nome["Cliente A"]["a_receber_vencimentos"] == "300"
    assert por_nome["Cliente B"]["receita"] == "0"
    assert por_nome["Cliente B"]["pago_periodo"] == "100"
    assert por_nome["Cliente B"]["a_pagar_vencimentos"] == "50"
    assert corpo["carteira"]["recebido_periodo"] == "700"
    assert corpo["carteira"]["pago_periodo"] == "100"


def test_lucratividade_clientes_intervalo_invertido_retorna_422() -> None:
    app.dependency_overrides[get_session] = sessao_override()
    usuario = usuario_teste("administrador", {"finance.view"})
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).get(
            "/v1/admin/financeiro/lucratividade/clientes?competencia_de=2026-02-01&competencia_ate=2026-01-01"
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 422


# --- Achado FASE7-7 da auditoria (04/09/2026): comissão de operador sobre
# receita, gerada na baixa e cancelada no estorno. Testadas diretamente
# (sem TestClient) por serem funções auxiliares chamadas de dentro de
# baixar()/estornar(), não endpoints próprios. ---


async def test_gerar_comissao_se_aplicavel_cria_quando_responsavel_comissionado() -> None:
    lancamento = LancamentoFinanceiro(id=1, organizacao_id=1, tipo="receber", lead_id=5)
    parcela = ParcelaFinanceira(id=10, organizacao_id=1, lancamento_id=1, numero=1, valor_pago=Decimal("1000"))
    parcela.lancamento = lancamento
    lead = Lead(id=5, organizacao_id=1, responsavel_id=7)
    operador = UsuarioOperacoes(id=7, organizacao_id=1, percentual_comissao=Decimal("10.00"))
    session = FakeSession(objetos_get=[lead, operador])

    await _gerar_comissao_se_aplicavel(session, parcela)

    comissoes = [obj for obj in session.adicionados if isinstance(obj, ComissaoFinanceira)]
    assert len(comissoes) == 1
    assert comissoes[0].valor_comissao == Decimal("100.00")
    assert comissoes[0].usuario_id == 7
    assert comissoes[0].parcela_id == 10


async def test_gerar_comissao_se_aplicavel_nao_cria_para_lancamento_a_pagar() -> None:
    lancamento = LancamentoFinanceiro(id=1, organizacao_id=1, tipo="pagar", lead_id=5)
    parcela = ParcelaFinanceira(id=10, organizacao_id=1, lancamento_id=1, numero=1, valor_pago=Decimal("1000"))
    parcela.lancamento = lancamento
    session = FakeSession()

    await _gerar_comissao_se_aplicavel(session, parcela)

    assert session.adicionados == []


async def test_gerar_comissao_se_aplicavel_nao_cria_sem_lead_vinculado() -> None:
    lancamento = LancamentoFinanceiro(id=1, organizacao_id=1, tipo="receber", lead_id=None)
    parcela = ParcelaFinanceira(id=10, organizacao_id=1, lancamento_id=1, numero=1, valor_pago=Decimal("1000"))
    parcela.lancamento = lancamento
    session = FakeSession()

    await _gerar_comissao_se_aplicavel(session, parcela)

    assert session.adicionados == []


async def test_gerar_comissao_se_aplicavel_nao_cria_sem_percentual_configurado() -> None:
    lancamento = LancamentoFinanceiro(id=1, organizacao_id=1, tipo="receber", lead_id=5)
    parcela = ParcelaFinanceira(id=10, organizacao_id=1, lancamento_id=1, numero=1, valor_pago=Decimal("1000"))
    parcela.lancamento = lancamento
    lead = Lead(id=5, organizacao_id=1, responsavel_id=7)
    operador = UsuarioOperacoes(id=7, organizacao_id=1, percentual_comissao=None)
    session = FakeSession(objetos_get=[lead, operador])

    await _gerar_comissao_se_aplicavel(session, parcela)

    assert session.adicionados == []


def _cenario_comissao(**comissao: object) -> tuple[ParcelaFinanceira, Lead, UsuarioOperacoes, ComissaoFinanceira]:
    lancamento = LancamentoFinanceiro(id=1, organizacao_id=1, tipo="receber", lead_id=5)
    parcela = ParcelaFinanceira(id=10, organizacao_id=1, lancamento_id=1, numero=1, valor_pago=Decimal("1000"))
    parcela.lancamento = lancamento
    lead = Lead(id=5, organizacao_id=1, responsavel_id=7)
    operador = UsuarioOperacoes(id=7, organizacao_id=1, percentual_comissao=Decimal("10.00"))
    base: dict = {
        "id": 3, "organizacao_id": 1, "usuario_id": 7, "lancamento_id": 1, "parcela_id": 10,
        "valor_base": Decimal("900"), "percentual": Decimal("10"), "valor_comissao": Decimal("90"),
        "status": "cancelada",
    }  # fmt: skip
    base.update(comissao)
    return parcela, lead, operador, ComissaoFinanceira(**base)


async def test_gerar_comissao_reativa_comissao_cancelada_ao_rebaixar_parcela_estornada() -> None:
    """Regressão: UNIQUE(parcela_id) + estorno que só cancela => nova baixa não pode inserir outra linha."""
    parcela, lead, operador, cancelada = _cenario_comissao()
    session = FakeSession([FakeResult(scalar=cancelada)], objetos_get=[lead, operador])

    anterior = await _gerar_comissao_se_aplicavel(session, parcela)

    assert session.adicionados == []
    assert cancelada.status == "pendente"
    assert cancelada.valor_base == Decimal("1000")
    assert cancelada.valor_comissao == Decimal("100.00")
    assert anterior is not None
    assert anterior["comissao_id"] == 3
    assert anterior["valor_comissao"] == "90"


async def test_gerar_comissao_reativada_devolve_pagamento_anterior_para_auditoria() -> None:
    parcela, lead, operador, cancelada = _cenario_comissao(pago_em=date(2026, 10, 1), pago_por="financeiro@teste.local")
    session = FakeSession([FakeResult(scalar=cancelada)], objetos_get=[lead, operador])

    anterior = await _gerar_comissao_se_aplicavel(session, parcela)

    assert anterior is not None
    assert anterior["pago_em"] == "2026-10-01"
    assert anterior["pago_por"] == "financeiro@teste.local"
    assert cancelada.pago_em is None
    assert cancelada.pago_por is None


async def test_gerar_comissao_reativa_com_o_responsavel_atual_do_lead() -> None:
    parcela, lead, operador, cancelada = _cenario_comissao(usuario_id=99)
    session = FakeSession([FakeResult(scalar=cancelada)], objetos_get=[lead, operador])

    await _gerar_comissao_se_aplicavel(session, parcela)

    assert cancelada.usuario_id == 7


@pytest.mark.parametrize("status", ["pendente", "paga"])
async def test_gerar_comissao_nao_duplica_nem_altera_comissao_ativa(status: str) -> None:
    parcela, lead, operador, ativa = _cenario_comissao(
        status=status, valor_base=Decimal("1000"), valor_comissao=Decimal("100")
    )
    session = FakeSession([FakeResult(scalar=ativa)], objetos_get=[lead, operador])

    anterior = await _gerar_comissao_se_aplicavel(session, parcela)

    assert anterior is None
    assert session.adicionados == []
    assert ativa.status == status
    assert ativa.valor_comissao == Decimal("100")


async def test_cancelar_comissao_da_parcela_marca_como_cancelada() -> None:
    comissao = ComissaoFinanceira(
        id=1, organizacao_id=1, usuario_id=7, lancamento_id=1, parcela_id=10,
        valor_base=Decimal("1000"), percentual=Decimal("10"), valor_comissao=Decimal("100"), status="pendente",
    )
    session = FakeSession([FakeResult(scalar=comissao)])

    await _cancelar_comissao_da_parcela(session, 10)

    assert comissao.status == "cancelada"


async def test_cancelar_comissao_da_parcela_sem_comissao_nao_faz_nada() -> None:
    session = FakeSession([FakeResult(scalar=None)])

    await _cancelar_comissao_da_parcela(session, 10)  # não deve levantar exceção


def test_listar_comissoes_filtra_por_usuario_e_status() -> None:
    comissao = ComissaoFinanceira(
        id=1, organizacao_id=1, usuario_id=7, lancamento_id=1, parcela_id=10,
        valor_base=Decimal("1000"), percentual=Decimal("10"), valor_comissao=Decimal("100"),
        status="pendente", pago_em=None, criado_em=date(2026, 1, 1),
    )
    app.dependency_overrides[get_session] = sessao_override(FakeResult(itens=[comissao]))
    usuario = usuario_teste("administrador", {"finance.view"})
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).get("/v1/admin/financeiro/comissoes?usuario_id=7&status=pendente")
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert len(corpo["itens"]) == 1
    assert corpo["itens"][0]["valor_comissao"] == "100"


def test_pagar_comissao_inexistente_retorna_404() -> None:
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=None))
    usuario = usuario_teste("administrador", {"finance.approve"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/comissoes/999/pagar", headers={"X-CSRF-Token": "csrf-teste"}
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 404


def test_pagar_comissao_ja_paga_retorna_409() -> None:
    comissao = ComissaoFinanceira(
        id=1, organizacao_id=1, usuario_id=7, lancamento_id=1, parcela_id=10,
        valor_base=Decimal("1000"), percentual=Decimal("10"), valor_comissao=Decimal("100"), status="paga",
    )
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=comissao))
    usuario = usuario_teste("administrador", {"finance.approve"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/comissoes/1/pagar", headers={"X-CSRF-Token": "csrf-teste"}
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 409


def test_pagar_comissao_pendente_com_sucesso() -> None:
    comissao = ComissaoFinanceira(
        id=1, organizacao_id=1, usuario_id=7, lancamento_id=1, parcela_id=10,
        valor_base=Decimal("1000"), percentual=Decimal("10"), valor_comissao=Decimal("100"), status="pendente",
    )
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=comissao))
    usuario = usuario_teste("administrador", {"finance.approve"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/comissoes/1/pagar", headers={"X-CSRF-Token": "csrf-teste"}
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 200
    assert comissao.status == "paga"
    assert comissao.pago_em == hoje_brasil()


# --- Pedido do usuário (22/09/2026): categorias e subcategorias
# financeiras. ---


def test_listar_categorias_retorna_hierarquia() -> None:
    raiz = CategoriaFinanceira(id=1, organizacao_id=1, nome="Aluguel", tipo="pagar", ativo=True)
    filha = CategoriaFinanceira(id=2, organizacao_id=1, nome="Aluguel - sede", tipo="pagar", categoria_pai_id=1, ativo=True)
    app.dependency_overrides[get_session] = sessao_override(FakeResult(itens=[raiz, filha]))
    usuario = usuario_teste("administrador", {"finance.view"})
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).get("/v1/admin/financeiro/categorias")
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 200
    itens = resposta.json()["itens"]
    assert [x["nome"] for x in itens] == ["Aluguel", "Aluguel - sede"]
    assert itens[1]["categoria_pai_id"] == 1


def test_criar_categoria_raiz_com_sucesso() -> None:
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=None))
    usuario = usuario_teste("administrador", {"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/categorias",
            json={"nome": "Honorários", "tipo": "receber"},
            headers={"X-CSRF-Token": "csrf-teste"},
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["nome"] == "Honorários"
    assert corpo["categoria_pai_id"] is None


def test_criar_subcategoria_herda_tipo_do_pai() -> None:
    pai = CategoriaFinanceira(id=1, organizacao_id=1, nome="Aluguel", tipo="pagar", ativo=True)
    app.dependency_overrides[get_session] = sessao_override(
        FakeResult(scalar=pai),
        FakeResult(scalar=None),
    )
    usuario = usuario_teste("administrador", {"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/categorias",
            json={"nome": "Aluguel - sede", "tipo": "receber", "categoria_pai_id": 1},
            headers={"X-CSRF-Token": "csrf-teste"},
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 201
    assert resposta.json()["tipo"] == "pagar"


def test_criar_subcategoria_de_subcategoria_retorna_422() -> None:
    avo_ja_e_sub = CategoriaFinanceira(id=2, organizacao_id=1, nome="Aluguel - sede", tipo="pagar", categoria_pai_id=1)
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=avo_ja_e_sub))
    usuario = usuario_teste("administrador", {"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/categorias",
            json={"nome": "Sub-sub", "categoria_pai_id": 2},
            headers={"X-CSRF-Token": "csrf-teste"},
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 422
    assert "subcategoria de outra subcategoria" in resposta.json()["detail"]


def test_criar_categoria_duplicada_retorna_409() -> None:
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=1))
    usuario = usuario_teste("administrador", {"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/categorias",
            json={"nome": "Aluguel", "tipo": "pagar"},
            headers={"X-CSRF-Token": "csrf-teste"},
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 409


def test_desativar_categoria_com_subcategorias_ativas_retorna_409() -> None:
    categoria = CategoriaFinanceira(id=1, organizacao_id=1, nome="Aluguel", tipo="pagar", ativo=True)
    app.dependency_overrides[get_session] = sessao_override(
        FakeResult(scalar=categoria),
        FakeResult(scalar=None),
        FakeResult(scalar=True),
    )
    usuario = usuario_teste("administrador", {"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).put(
            "/v1/admin/financeiro/categorias/1",
            json={"nome": "Aluguel", "tipo": "pagar", "ativo": False},
            headers={"X-CSRF-Token": "csrf-teste"},
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 409
    assert "Desative as subcategorias" in resposta.json()["detail"]


def test_editar_categoria_inexistente_retorna_404() -> None:
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=None))
    usuario = usuario_teste("administrador", {"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    try:
        resposta = TestClient(app).put(
            "/v1/admin/financeiro/categorias/999",
            json={"nome": "Aluguel", "tipo": "pagar"},
            headers={"X-CSRF-Token": "csrf-teste"},
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 404


# --- Pedido do usuário (22/09/2026): grade estilo Excel para lançar
# vários lançamentos de uma vez (POST /lancamentos/lote). ---


def test_criar_lancamentos_em_lote_com_sucesso() -> None:
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=1), FakeResult(scalar=1))
    usuario = usuario_teste("administrador", {"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    payload = {
        "tipo": "pagar",
        "itens": [
            {"descricao": "Aluguel", "valor_total": 100, "primeiro_vencimento": "2026-10-05", "quantidade_parcelas": 1, "conta_contabil_id": 1},
            {"descricao": "Luz", "valor_total": 200, "primeiro_vencimento": "2026-10-10", "quantidade_parcelas": 1, "conta_contabil_id": 1},
        ],
    }
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/lancamentos/lote",
            json=payload,
            headers={"X-CSRF-Token": "csrf-teste"},
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["total_linhas"] == 2
    assert corpo["criados"] == 2
    assert corpo["erros"] == 0
    assert len(corpo["ids"]) == 2


def test_criar_lancamentos_em_lote_reporta_linha_com_parcelamento_invalido() -> None:
    forma = FormaPagamentoFinanceira(
        id=5, organizacao_id=1, nome="Boleto", tipo="boleto", permite_parcelamento=False, maximo_parcelas=1, ativo=True
    )
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=1), FakeResult(scalar=forma))
    usuario = usuario_teste("administrador", {"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    payload = {
        "tipo": "pagar",
        "itens": [
            {
                "descricao": "Compra parcelada",
                "valor_total": 300,
                "primeiro_vencimento": "2026-10-05",
                "quantidade_parcelas": 3,
                "forma_pagamento_id": 5,
                "conta_contabil_id": 1,
            },
        ],
    }
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/lancamentos/lote",
            json=payload,
            headers={"X-CSRF-Token": "csrf-teste"},
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["criados"] == 0
    assert corpo["erros"] == 1
    assert "no máximo 1" in corpo["exemplos_erros"][0]


def test_criar_lancamentos_em_lote_infere_competencia_do_vencimento() -> None:
    app.dependency_overrides[get_session] = sessao_override(FakeResult(scalar=1))
    usuario = usuario_teste("administrador", {"finance.manage"})
    object.__setattr__(usuario, "csrf_hash", hash_token("csrf-teste"))
    app.dependency_overrides[obter_usuario_atual] = auth_override(usuario)
    payload = {
        "tipo": "receber",
        "itens": [
            {"descricao": "Honorários", "valor_total": 500, "primeiro_vencimento": "2026-11-20", "quantidade_parcelas": 1, "conta_contabil_id": 1},
        ],
    }
    try:
        resposta = TestClient(app).post(
            "/v1/admin/financeiro/lancamentos/lote",
            json=payload,
            headers={"X-CSRF-Token": "csrf-teste"},
        )
    finally:
        app.dependency_overrides.clear()
    assert resposta.status_code == 201
    assert resposta.json()["criados"] == 1


def test_filtro_vencidas_exclui_pagas_e_canceladas_e_usa_hoje_do_brasil() -> None:
    usuario = usuario_teste(perfil="financeiro", permissoes={"finance.view"})
    sem_filtro = _filtros(usuario, None, None, None, None, None)
    vencidas = _filtros(usuario, None, None, None, None, None, vencidas=True)

    assert len(vencidas) == len(sem_filtro) + 3
    sql = " ".join(str(c.compile(compile_kwargs={"literal_binds": False})) for c in vencidas[len(sem_filtro) :])
    assert "lancamentos_financeiros.status !=" in sql
    assert "parcelas_financeiras.status !=" in sql
    assert "parcelas_financeiras.vencimento <" in sql
