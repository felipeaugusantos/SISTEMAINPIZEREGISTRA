"""Cenário de duas organizações para a matriz de isolamento (#319).

Cria uma linha em TODAS as tabelas com organizacao_id, para as duas
organizações, a partir dos modelos do SQLAlchemy. Uma tabela nova entra
sozinha na matriz; se ela exigir um valor específico (constraint CHECK),
acrescente-o em VALORES.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncConnection

from app.database import Base

# Catálogos sem organizacao_id que as tabelas por organização referenciam.
# Uma linha só, compartilhada pelas duas organizações.
COMPARTILHADAS = {
    "planos_saas",
    "processos",
    "titulares",
    "movimentacoes",
    "feature_flags",
    "versoes_sistema",
    "regras_juridicas_versionadas",
    "retribuicoes_inpi",
}

VALORES: dict[str, dict] = {
    "contas_financeiras": {"tipo": "corrente"},
    "movimentos_conta_financeira": {"tipo": "ajuste", "valor": 10},
    "apontamentos_horas": {"horas": Decimal("1")},
    "politicas_privacidade": {"conteudo": "conteudo", "sha256": "0" * 64, "status": "rascunho", "versao": "1.0"},
    "prospect_fontes": {"tipo": "importacao_manual"},
    "supressoes_prospeccao": {"email": "suprimido@example.test"},
    "bloqueios_retencao": {"categoria": "lead"},
    "politicas_retencao": {"categoria": "lead", "prazo_dias": 90},
    "simulacoes_retencao": {"categoria": "lead", "prazo_dias": 90},
    "eventos_dominio": {"dominio": "crm"},
    "processos": {"tipo": "marca"},
    "lembretes_crm": {"tipo": "retorno"},
    "problemas_versoes_sistema": {"categoria": "erro", "gravidade": "baixa"},
    "feature_flags_eventos": {"grupo": "ambiente_interno", "tipo": "uso"},
    "feature_flags_organizacoes": {"estado": "ativo"},
    "versoes_sistema": {"commit_sha": "0" * 40, "tipo_atualizacao": "correcao", "conteudo_hash": "0" * 64,
                        "modulos_afetados": [], "evidencias_testes": [], "riscos_conhecidos": []},
    "prospect_triagens": {"classificacao": "nao_localizado"},
}


class Cenario:
    """Linhas criadas por organização: ``linhas['a']['leads']`` é um dict com as colunas."""

    def __init__(self) -> None:
        self.marcas = {t: f"ISO{t.upper()}{uuid4().hex[:8]}" for t in ("a", "b")}
        self.linhas: dict[str, dict[str, dict]] = {"a": {}, "b": {}, "comum": {}}
        self.falhas: dict[str, str] = {}
        self._sequencia = 0

    def org(self, tenant: str) -> int:
        return self.linhas[tenant]["organizacoes"]["id"]

    def _valor(self, coluna: sa.Column, tenant: str):
        self._sequencia += 1
        tipo = coluna.type
        marca = self.marcas.get(tenant, "ISOC")
        if type(tipo).__name__.lower() == "vector":
            return [0.0] * tipo.dim
        if isinstance(tipo, sa.Enum):
            return tipo.enums[0]
        if isinstance(tipo, sa.String):
            texto = f"{marca}-{self._sequencia}-{uuid4().hex[:6]}"
            if "email" in coluna.name:
                texto = f"{marca.lower()}.{self._sequencia}@example.test"
            return texto[: tipo.length] if tipo.length else texto
        if isinstance(tipo, sa.Boolean):
            return False
        if isinstance(tipo, sa.Integer):
            return self._sequencia
        if isinstance(tipo, sa.Numeric):
            return Decimal("1")
        if isinstance(tipo, sa.DateTime):
            return datetime.now(UTC)
        if isinstance(tipo, sa.Date):
            return date.today()
        if isinstance(tipo, sa.JSON):
            return {}
        if isinstance(tipo, sa.LargeBinary):
            return marca.encode()
        if isinstance(tipo, sa.Uuid):
            return uuid4()
        if isinstance(tipo, sa.ARRAY):
            return []
        return hashlib.sha256(marca.encode()).hexdigest()

    async def criar(self, conn: AsyncConnection, tabela: sa.Table, tenant: str, pilha: tuple = ()) -> dict:
        dono = "comum" if tabela.name in COMPARTILHADAS else tenant
        if tabela.name in self.linhas[dono]:
            return self.linhas[dono][tabela.name]
        pilha = (*pilha, tabela.name)
        valores = dict(VALORES.get(tabela.name, {}))
        if "organizacao_id" in tabela.c and tabela.name != "organizacoes":
            await self.criar(conn, Base.metadata.tables["organizacoes"], tenant)
            valores["organizacao_id"] = self.org(tenant)
        for coluna in tabela.c:
            if coluna.name in valores:
                continue
            chave = next(iter(coluna.foreign_keys), None)
            if chave is not None:
                alvo = chave.column.table
                # FK opcional só é preenchida quando não fecha um ciclo: liga os
                # registros da mesma organização entre si.
                if alvo.name in pilha:
                    continue
                if coluna.nullable and alvo.name not in Base.metadata.tables:
                    continue
                pai = await self.criar(conn, alvo, tenant, pilha)
                if pai:
                    valores[coluna.name] = pai[chave.column.name]
                continue
            automatica = coluna.primary_key and isinstance(coluna.type, sa.Integer)
            if coluna.nullable or coluna.default is not None or coluna.server_default is not None or automatica:
                continue
            valores[coluna.name] = self._valor(coluna, dono)
        try:
            async with conn.begin_nested():
                resultado = await conn.execute(tabela.insert().values(valores).returning(*tabela.c))
                linha = dict(resultado.mappings().one())
        except sa.exc.StatementError as erro:
            self.falhas[f"{dono}:{tabela.name}"] = str(erro.orig).splitlines()[0]
            return {}
        self.linhas[dono][tabela.name] = linha
        return linha


def tabelas_por_organizacao() -> list[str]:
    return sorted(nome for nome, tabela in Base.metadata.tables.items() if "organizacao_id" in tabela.c)


async def semear(conn: AsyncConnection) -> Cenario:
    import app.models  # noqa: F401  (registra os modelos no metadata)

    cenario = Cenario()
    for tenant in ("a", "b"):
        await cenario.criar(conn, Base.metadata.tables["organizacoes"], tenant)
        for nome in tabelas_por_organizacao():
            await cenario.criar(conn, Base.metadata.tables[nome], tenant)
    return cenario
