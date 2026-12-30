"""Importação de extrato CSV (prévia, hash do arquivo, sobreposição) contra o Postgres real."""

import io

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from starlette.requests import Request

from app.api.conciliacao import importar_extrato, previa_importacao
from app.settings import get_settings
from tests.conftest import usuario_teste


def _sessao(conexao) -> AsyncSession:
    return AsyncSession(bind=conexao, join_transaction_mode="create_savepoint", expire_on_commit=False)


def _request() -> Request:
    return Request({"type": "http", "method": "POST", "headers": [], "client": ("127.0.0.1", 50000)})


def _arquivo(texto: str, nome: str = "extrato.csv") -> UploadFile:
    return UploadFile(file=io.BytesIO(texto.encode("utf-8")), filename=nome)


CSV = (
    "Data;Histórico;Valor\n"
    "05/10/2026;PIX RECEBIDO ACME;1.500,00\n"
    "06/10/2026;TARIFA BANCARIA;-39,90\n"
    "Saldo final;;5.000,00\n"
)


async def test_previa_importacao_hash_e_sobreposicao() -> None:
    engine = create_async_engine(get_settings().database_url)
    try:
        async with engine.connect() as conexao:
            transacao = await conexao.begin()
            try:
                org = (await conexao.execute(text("SELECT id FROM organizacoes ORDER BY id LIMIT 1"))).scalar_one()
                usuario_id = (
                    await conexao.execute(
                        text(
                            "INSERT INTO usuarios_operacoes (nome, usuario, email, senha_hash, organizacao_id) "
                            "VALUES ('Conciliacao CSV', 'conc-csv', 'conc-csv@example.test', 'x', :org) RETURNING id"
                        ),
                        {"org": org},
                    )
                ).scalar_one()
                usuario = usuario_teste("administrador", {"finance.manage"})
                object.__setattr__(usuario, "organizacao_id", org)
                object.__setattr__(usuario, "id", usuario_id)

                previa = await previa_importacao(_sessao(conexao), usuario, _arquivo(CSV))
                assert (previa["formato"], previa["total"], previa["novas"], previa["duplicadas"]) == ("csv", 2, 2, 0)
                assert previa["ja_importado"] is None and previa["erros_total"] == 1
                assert previa["erros"][0]["linha"] == 4
                assert str(previa["creditos"]) == "1500.00" and str(previa["debitos"]) == "39.90"
                # A prévia não grava nada.
                assert (
                    await conexao.execute(
                        text(
                            "SELECT count(*) FROM extratos_bancarios WHERE hash_arquivo IS NOT NULL AND nome_arquivo = 'extrato.csv'"
                        )
                    )
                ).scalar_one() == 0

                feito = await importar_extrato(_request(), _sessao(conexao), usuario, _arquivo(CSV))
                assert (feito["formato"], feito["importadas"], feito["duplicadas"], feito["linhas_ignoradas"]) == (
                    "csv",
                    2,
                    0,
                    1,
                )

                depois = await previa_importacao(_sessao(conexao), usuario, _arquivo(CSV))
                assert depois["ja_importado"] and "extrato.csv" in depois["ja_importado"]
                assert (depois["novas"], depois["duplicadas"]) == (0, 2)
                assert all(linha["duplicada"] for linha in depois["amostra"])

                with pytest.raises(HTTPException) as repetido:
                    await importar_extrato(_request(), _sessao(conexao), usuario, _arquivo(CSV, "copia.csv"))
                assert repetido.value.status_code == 409 and "já foi importado" in repetido.value.detail

                # Extrato que se sobrepõe: a linha repetida não duplica, só a nova entra.
                sobreposto = CSV.split("Saldo final")[0] + "07/10/2026;LUZ;-300,00\n"
                novo = await importar_extrato(
                    _request(), _sessao(conexao), usuario, _arquivo(sobreposto, "outubro.csv")
                )
                assert (novo["importadas"], novo["duplicadas"]) == (1, 2)
            finally:
                await transacao.rollback()
    finally:
        await engine.dispose()
