from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.plano_contas import GRUPOS_DRE


class CategoriaCreate(BaseModel):
    nome: str = Field(min_length=2, max_length=120)
    tipo: Literal["pagar", "receber", "ambos"] = "ambos"
    # Pedido do usuário (22/09/2026): subcategoria. Ignorado (sobrescrito
    # pelo tipo do pai) quando categoria_pai_id é informado -- ver
    # _salvar_categoria.
    categoria_pai_id: int | None = Field(default=None, ge=1)
    ativo: bool = True


class PlanoContasCreate(BaseModel):
    codigo: str = Field(min_length=1, max_length=20)
    nome: str = Field(min_length=2, max_length=150)
    natureza: Literal["receita", "despesa"]
    grupo_dre: Literal[*GRUPOS_DRE]  # type: ignore[valid-type]
    conta_pai_id: int | None = None


class FormaPagamentoCreate(BaseModel):
    nome: str = Field(min_length=2, max_length=120)
    tipo: Literal["pix", "boleto", "transferencia", "cartao_credito", "cartao_debito", "dinheiro", "outro"] = "outro"
    permite_parcelamento: bool = False
    maximo_parcelas: int = Field(default=1, ge=1, le=120)
    ativo: bool = True


class LancamentoCreate(BaseModel):
    tipo: Literal["pagar", "receber"]
    descricao: str = Field(min_length=3, max_length=240)
    documento: str | None = Field(default=None, max_length=80)
    competencia: date
    valor_total: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    primeiro_vencimento: date
    quantidade_parcelas: int = Field(default=1, ge=1, le=120)
    empresa_id: int | None = None
    categoria_id: int | None = None
    conta_contabil_id: int = Field(ge=1)
    forma_pagamento_id: int | None = None
    observacoes: str | None = Field(default=None, max_length=4000)


class LancamentoLoteItem(BaseModel):
    descricao: str = Field(min_length=3, max_length=240)
    documento: str | None = Field(default=None, max_length=80)
    # Pedido do usuário (22/09/2026): grade estilo Excel para lançar várias
    # contas de uma vez -- sem coluna de competência na grade (pra ela caber
    # numa tela), sempre infere do primeiro vencimento quando omitida (mesmo
    # comportamento da importação de planilha).
    competencia: date | None = None
    valor_total: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    primeiro_vencimento: date
    quantidade_parcelas: int = Field(default=1, ge=1, le=120)
    empresa_id: int | None = None
    categoria_id: int | None = None
    conta_contabil_id: int = Field(ge=1)
    forma_pagamento_id: int | None = None
    observacoes: str | None = Field(default=None, max_length=4000)


class LancamentoLote(BaseModel):
    tipo: Literal["pagar", "receber"]
    itens: list[LancamentoLoteItem] = Field(min_length=1, max_length=50)


class EmpresaFinanceiraCreate(BaseModel):
    nome: str = Field(min_length=2, max_length=200)
    documento: str | None = Field(default=None, max_length=18)
    email: str | None = Field(default=None, max_length=254)
    telefone: str | None = Field(default=None, max_length=30)
    segmento: str | None = Field(default=None, max_length=80)
    observacoes: str | None = Field(default=None, max_length=2000)


class LancamentoUpdate(BaseModel):
    descricao: str = Field(min_length=3, max_length=240)
    documento: str | None = Field(default=None, max_length=80)
    competencia: date
    valor_total: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    primeiro_vencimento: date
    quantidade_parcelas: int = Field(default=1, ge=1, le=120)
    empresa_id: int | None = None
    categoria_id: int | None = None
    conta_contabil_id: int = Field(ge=1)
    forma_pagamento_id: int | None = None
    observacoes: str | None = Field(default=None, max_length=4000)


class GeracaoTitulosInput(BaseModel):
    tipo: Literal["pagar", "receber"]
    descricao: str = Field(min_length=3, max_length=240)
    empresa_id: int = Field(ge=1)
    valor: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    modo_valor: Literal["total", "por_titulo"]
    quantidade_parcelas: int | None = Field(default=None, ge=1, le=120)
    duracao_meses: int | None = Field(default=None, ge=1, le=120)
    primeiro_vencimento: date
    regra_vencimento: Literal["dia_fixo", "intervalo"]
    dia_fixo: int | None = Field(default=None, ge=1, le=31)
    intervalo_dias: int | None = Field(default=None, ge=1, le=365)
    categoria_id: int | None = Field(default=None, ge=1)
    conta_contabil_id: int = Field(ge=1)
    chave_requisicao: str = Field(min_length=16, max_length=64)


class BaixaCreate(BaseModel):
    valor_pago: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    pago_em: date
    forma_pagamento_id: int
    # Conta onde o dinheiro entrou ou saiu; sem ela a baixa não entra em nenhum saldo de conta.
    conta_id: int | None = Field(default=None, ge=1)
    observacoes: str | None = Field(default=None, max_length=1000)


class Justificativa(BaseModel):
    motivo: str = Field(min_length=5, max_length=1000)
