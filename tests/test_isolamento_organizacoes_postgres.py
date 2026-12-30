"""Matriz de isolamento entre duas organizações com PostgreSQL real (#319).

Camada de banco: toda tabela com organizacao_id. Camada de API: toda rota do
OpenAPI, chamada pela organização A com os identificadores da organização B.
"""

import io
import re
import zipfile

import pytest
import sqlalchemy as sa

from app.database import Base
from app.worker import processar
from tests.isolamento_cenario import tabelas_por_organizacao
from tests.isolamento_harness import (
    chamar,
    cliente_http,
    corpo_de_exemplo,
    definir_perfil,
    eh_de_organizacao,
    mundo_isolado,
    operacoes,
    tabela_do_parametro,
)

# Mesma exceção documentada em docker/verificar-rls.sh.
TABELAS_GLOBAIS = {"feature_flags_eventos"}
# Respondem 200 a um id alheio sem ler nem alterar nada dele: a consulta é
# filtrada pela própria organização e a operação é idempotente. O retrato da B
# continua sendo conferido.
IDEMPOTENTES = {("delete", "/v1/admin/confiabilidade/retencao/leads/{lead_id}/legal-hold")}
PERFIS = ("administrador", "supervisor", "comercial", "financeiro", "tecnico", "auditor", "operador")


async def _tentar(conn, sql: str, parametros: dict) -> tuple[str, int]:
    """Executa num savepoint que sempre é desfeito. Devolve ('ok', linhas) ou (sqlstate, 0)."""
    ponto = await conn.begin_nested()
    try:
        resultado = await conn.execute(sa.text(sql), parametros)
        return "ok", resultado.scalar_one() if resultado.returns_rows else resultado.rowcount
    except sa.exc.DBAPIError as erro:
        return getattr(erro.orig, "sqlstate", "?"), 0
    finally:
        await ponto.rollback()


@pytest.mark.asyncio
async def test_banco_nenhuma_tabela_por_organizacao_cruza_dados(monkeypatch) -> None:
    falhas: list[str] = []
    async with mundo_isolado(monkeypatch) as mundo:
        org_a, org_b = mundo.cenario.org("a"), mundo.cenario.org("b")
        await mundo.conn.execute(
            sa.text("SELECT set_config('app.organizacao_id', :org, true), set_config('app.superadmin', 'false', true)"),
            {"org": str(org_a)},
        )
        for nome in tabelas_por_organizacao():
            if nome in TABELAS_GLOBAIS:
                continue
            contar = f"SELECT count(*) FROM {nome} WHERE organizacao_id = :org"
            estado, proprias = await _tentar(mundo.conn, contar, {"org": org_a})
            if estado != "ok" or proprias < 1:
                falhas.append(f"{nome}: a própria organização não enxerga a linha ({estado}, {proprias})")
            tentativas = {
                "ler": (contar, {"org": org_b}),
                "alterar": (f"UPDATE {nome} SET organizacao_id = organizacao_id WHERE organizacao_id = :org",
                            {"org": org_b}),
                "apagar": (f"DELETE FROM {nome} WHERE organizacao_id = :org", {"org": org_b}),
            }  # fmt: skip
            for acao, (sql, parametros) in tentativas.items():
                estado, linhas = await _tentar(mundo.conn, sql, parametros)
                if estado == "ok" and linhas:
                    falhas.append(f"{nome}: {acao} alcançou {linhas} linha(s) da outra organização")

            # Mover a própria linha para a outra organização tem de ser recusado pelo banco.
            estado, linhas = await _tentar(
                mundo.conn,
                f"UPDATE {nome} SET organizacao_id = :destino WHERE organizacao_id = :origem",
                {"destino": org_b, "origem": org_a},
            )
            if estado == "ok" and linhas:
                falhas.append(f"{nome}: moveu {linhas} linha(s) para a outra organização")

            colunas = [c.name for c in Base.metadata.tables[nome].c if not (c.primary_key and c.name == "id")]
            selecao = ", ".join(":destino" if c == "organizacao_id" else f'"{c}"' for c in colunas)
            lista = ", ".join(f'"{c}"' for c in colunas)
            estado, linhas = await _tentar(
                mundo.conn,
                f"INSERT INTO {nome} ({lista}) SELECT {selecao} FROM {nome} WHERE organizacao_id = :origem",
                {"destino": org_b, "origem": org_a},
            )
            if estado == "ok" and linhas:
                falhas.append(f"{nome}: inseriu linha na outra organização")
    assert not falhas, "\n".join(falhas)


def _texto_da_resposta(conteudo: bytes) -> str:
    """Planilhas são zip: abre para procurar o marcador dentro."""
    if conteudo[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(conteudo)) as pacote:
            return " ".join(pacote.read(n).decode("utf-8", "ignore") for n in pacote.namelist())
    return conteudo.decode("utf-8", "ignore")


def _montar(caminho: str, mundo, donos: dict[str, str]) -> str | None:
    """Preenche a URL com os ids; ``donos`` diz de qual organização é cada parâmetro."""
    url = caminho
    for nome in re.findall(r"{(\w+)}", caminho):
        if not eh_de_organizacao(nome, caminho):
            textos = {"codigo", "tipo", "provedor", "chave", "adaptador", "job_id", "item_id"}
            valor = "sistema" if nome == "fonte" else "x" if nome in textos else 1
        else:
            tabela = tabela_do_parametro(nome, caminho)
            linhas = mundo.cenario.linhas[donos[nome]]
            linha = linhas.get(tabela) or mundo.cenario.linhas["comum"].get(tabela)
            if linha is None:
                return None
            valor = linha["id"]
        url = url.replace(f"{{{nome}}}", str(valor))
    return url


def _parametros_de_organizacao(caminho: str) -> list[str]:
    return [n for n in re.findall(r"{(\w+)}", caminho) if eh_de_organizacao(n, caminho)]


def test_toda_rota_com_identificador_esta_classificada() -> None:
    """Parâmetro novo precisa dizer a que tabela pertence, senão a rota ficaria fora da matriz."""
    sem_classe = sorted(
        {
            f"{caminho}: {nome}"
            for _, caminho, _ in operacoes()
            for nome in _parametros_de_organizacao(caminho)
            if tabela_do_parametro(nome, caminho) is None
        }
    )
    assert not sem_classe, "\n".join(sem_classe)


async def _varrer_ids_da_outra(mundo, *, portal: bool, metodos: set[str]) -> tuple[list[str], dict[str, int]]:
    falhas: list[str] = []
    contagem = {"chamadas": 0, "recusadas": 0, "controle_positivo": 0, "inconclusivas": 0}
    marca_b = mundo.cenario.marcas["b"].lower()
    async with cliente_http(mundo, portal=portal) as cliente:
        for metodo, caminho, operacao in operacoes():
            eh_portal = "/portal/" in caminho and not caminho.startswith("/v1/admin")
            nomes = _parametros_de_organizacao(caminho)
            if eh_portal != portal or metodo not in metodos or not nomes:
                continue
            # Tudo da B; e, com dois ou mais ids, pai da A com filho da B.
            combinacoes = [{n: "b" for n in nomes}]
            if len(nomes) > 1:
                combinacoes.append({**{n: "a" for n in nomes[:-1]}, nomes[-1]: "b"})
            corpo = corpo_de_exemplo(operacao) or {}
            for donos in combinacoes:
                url = _montar(caminho, mundo, donos)
                if url is None:
                    falhas.append(f"{metodo.upper()} {caminho}: sem registro para montar a URL")
                    continue
                resposta = await chamar(mundo, cliente, metodo, url, **corpo)
                contagem["chamadas"] += 1
                rotulo = f"{metodo.upper()} {caminho} {donos} -> {resposta.status_code}"
                if marca_b in _texto_da_resposta(resposta.content).lower():
                    falhas.append(f"{rotulo}: resposta contém dados da outra organização")
                if resposta.status_code in (401, 403, 404):
                    contagem["recusadas"] += 1
                elif resposta.is_success and (metodo, caminho) not in IDEMPOTENTES:
                    falhas.append(f"{rotulo}: aceitou id de outra organização: {resposta.text[:150]}")
                else:
                    contagem["inconclusivas"] += 1
            if metodo == "get":
                url = _montar(caminho, mundo, {n: "a" for n in nomes})
                if url and (await chamar(mundo, cliente, metodo, url)).is_success:
                    contagem["controle_positivo"] += 1
    return falhas, contagem


@pytest.mark.asyncio
async def test_api_ids_de_outra_organizacao_sao_recusados_e_nada_muda(monkeypatch) -> None:
    async with mundo_isolado(monkeypatch) as mundo:
        antes = await mundo.retrato("b")
        falhas, contagem = await _varrer_ids_da_outra(
            mundo, portal=False, metodos={"get", "post", "put", "patch", "delete"}
        )
        depois = await mundo.retrato("b")
    print("operadores:", contagem)
    falhas += [f"{tabela}: linhas da outra organização mudaram" for tabela in antes if antes[tabela] != depois[tabela]]
    assert not falhas, "\n".join(falhas)
    # Sem isto, uma rota quebrada (ou um login que não funciona) passaria como "recusou tudo".
    assert contagem["controle_positivo"] >= 30, contagem


@pytest.mark.asyncio
async def test_portal_do_cliente_nao_acessa_outra_organizacao(monkeypatch) -> None:
    async with mundo_isolado(monkeypatch) as mundo:
        antes = await mundo.retrato("b")
        falhas, contagem = await _varrer_ids_da_outra(
            mundo, portal=True, metodos={"get", "post", "put", "patch", "delete"}
        )
        async with cliente_http(mundo, portal=True) as cliente:
            listas = await _varrer_listas(mundo, cliente, portal=True)
        depois = await mundo.retrato("b")
    print("portal:", contagem, listas[1])
    falhas += listas[0]
    falhas += [f"{tabela}: linhas da outra organização mudaram" for tabela in antes if antes[tabela] != depois[tabela]]
    assert not falhas, "\n".join(falhas)
    assert listas[1]["com_dados_proprios"] >= 3, listas[1]


async def _varrer_listas(mundo, cliente, *, portal: bool) -> tuple[list[str], dict[str, int]]:
    """GET sem id (listas, painéis, relatórios, exportações): nada da B pode aparecer."""
    falhas: list[str] = []
    contagem = {"chamadas": 0, "respondidas": 0, "com_dados_proprios": 0}
    marca_a, marca_b = (mundo.cenario.marcas[t].lower() for t in ("a", "b"))
    for metodo, caminho, _ in operacoes():
        eh_portal = "/portal/" in caminho and not caminho.startswith("/v1/admin")
        if metodo != "get" or "{" in caminho or eh_portal != portal:
            continue
        for consulta in ({}, {"q": mundo.cenario.marcas["b"], "busca": mundo.cenario.marcas["b"]}):
            resposta = await chamar(mundo, cliente, "get", caminho, params=consulta)
            contagem["chamadas"] += 1
            if not resposta.is_success:
                continue
            contagem["respondidas"] += 1
            texto = _texto_da_resposta(resposta.content).lower()
            # O termo buscado pode voltar ecoado na resposta; isso não é vazamento.
            if consulta:
                texto = texto.replace(f'"{marca_b}"', "")
            if marca_b in texto:
                falhas.append(f"GET {caminho} {consulta or ''}: resposta contém dados da outra organização")
            if marca_a in texto:
                contagem["com_dados_proprios"] += 1
    return falhas, contagem


@pytest.mark.asyncio
@pytest.mark.parametrize("perfil", PERFIS)
async def test_perfil_nao_enxerga_outra_organizacao(monkeypatch, perfil: str) -> None:
    async with mundo_isolado(monkeypatch) as mundo:
        await definir_perfil(mundo, perfil)
        falhas, contagem = await _varrer_ids_da_outra(mundo, portal=False, metodos={"get"})
        async with cliente_http(mundo) as cliente:
            falhas_listas, listas = await _varrer_listas(mundo, cliente, portal=False)
    print(perfil, contagem, listas)
    assert not falhas + falhas_listas, "\n".join(falhas + falhas_listas)
    assert listas["respondidas"] >= 1, listas


# Jobs da fila que recebem organização + id. O worker roda como superadmin, então
# aqui o RLS não protege: só o filtro do próprio job.
JOBS = (
    ("prospeccao.enriquecer_prospect", "prospect_id", "prospects"),
    ("prospeccao.triar_marca_prospect", "prospect_id", "prospects"),
    ("prospeccao.calcular_score", "prospect_id", "prospects"),
    ("prospeccao.coletar_campanha", "campanha_id", "campanhas_prospeccao"),
)


@pytest.mark.asyncio
async def test_fila_job_de_uma_organizacao_nao_altera_a_outra(monkeypatch) -> None:
    async def nao_enfileirar(*args, **kwargs):
        return {}

    monkeypatch.setattr("app.worker.enfileirar", nao_enfileirar)
    async with mundo_isolado(monkeypatch) as mundo:
        antes = await mundo.retrato("b")
        falhas = []
        for tipo, chave, tabela in JOBS:
            payload = {
                "organizacao_id": mundo.cenario.org("a"),
                chave: mundo.cenario.linhas["b"][tabela]["id"],
            }
            await mundo.limpar_contexto()
            try:
                await processar(tipo, payload)
            except Exception as erro:  # recusar com erro também é isolamento
                print(tipo, "->", type(erro).__name__)
        depois = await mundo.retrato("b")
        falhas += [f"{t}: linhas da outra organização mudaram" for t in antes if antes[t] != depois[t]]

        # Controle positivo: o mesmo job, na própria organização, produz efeito.
        proprio = await mundo.retrato("a")
        await mundo.limpar_contexto()
        await processar(
            "prospeccao.calcular_score",
            {"organizacao_id": mundo.cenario.org("a"), "prospect_id": mundo.cenario.linhas["a"]["prospects"]["id"]},
        )
        assert await mundo.retrato("a") != proprio, "o job não fez nada nem na própria organização"
    assert not falhas, "\n".join(falhas)
