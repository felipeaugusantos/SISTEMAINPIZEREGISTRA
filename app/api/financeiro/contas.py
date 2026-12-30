"""Contas financeiras: onde o dinheiro está, com saldo, transferências e ajustes.

O saldo de uma conta não é gravado, é calculado numa data ``D``:

    saldo(D) = saldo_inicial
             + recebimentos baixados na conta   (pago_em entre data_saldo_inicial e D)
             - pagamentos baixados na conta     (idem)
             + movimentos (transferências e ajustes) entre data_saldo_inicial e D

Como o saldo sai das baixas, estornar uma baixa corrige o saldo sozinho. Baixas feitas sem
escolher conta (inclusive todas as anteriores a este recurso) não entram em nenhum saldo.
Transferência são duas linhas ligadas por ``transferencia_id`` (saída e entrada), então o
total das contas não muda. Conta não é apagada, só desativada.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.financeiro.comum import (
    PREFIXO_FINANCEIRO,
    ApproveDep,
    ManageDep,
    SessionDep,
    ViewDep,
    _auditar,
)
from app.datas import hoje_brasil
from app.models import ContaFinanceira, LancamentoFinanceiro, MovimentoContaFinanceira, ParcelaFinanceira

router = APIRouter(prefix=PREFIXO_FINANCEIRO, tags=["financeiro"])

TipoConta = Literal["corrente", "poupanca", "caixa", "investimento", "outra"]
LIMITE_VALOR = Decimal("999999999999.99")
MAXIMO_DIAS_EXTRATO = 366
ZERO = Decimal(0)


class ContaCreate(BaseModel):
    nome: str = Field(min_length=2, max_length=80)
    tipo: TipoConta = "corrente"
    saldo_inicial: Decimal = Field(default=ZERO, ge=-LIMITE_VALOR, le=LIMITE_VALOR, max_digits=14, decimal_places=2)
    data_saldo_inicial: date | None = None

    @field_validator("nome")
    @classmethod
    def _nome_sem_espacos(cls, valor: str) -> str:
        valor = valor.strip()
        if len(valor) < 2:
            raise ValueError("Informe o nome da conta")
        return valor


class ContaUpdate(BaseModel):
    nome: str | None = Field(default=None, min_length=2, max_length=80)
    tipo: TipoConta | None = None
    ativa: bool | None = None


class TransferenciaCreate(BaseModel):
    origem_id: int = Field(ge=1)
    destino_id: int = Field(ge=1)
    valor: Decimal = Field(gt=0, le=LIMITE_VALOR, max_digits=14, decimal_places=2)
    data: date
    descricao: str | None = Field(default=None, max_length=200)


class AjusteCreate(BaseModel):
    valor: Decimal = Field(ge=-LIMITE_VALOR, le=LIMITE_VALOR, max_digits=14, decimal_places=2)
    data: date
    motivo: str = Field(min_length=5, max_length=200)

    @field_validator("valor")
    @classmethod
    def _nao_zero(cls, valor: Decimal) -> Decimal:
        if valor == 0:
            raise ValueError("O ajuste não pode ser zero")
        return valor


def calcular_saldos(
    contas: list[ContaFinanceira],
    baixas: dict[int, Decimal],
    movimentos: dict[int, Decimal],
    ate: date,
) -> dict[int, Decimal]:
    """Saldo de cada conta em ``ate``. Conta que ainda não começou (saldo inicial depois de ``ate``) vale zero."""
    saldos: dict[int, Decimal] = {}
    for conta in contas:
        if conta.data_saldo_inicial > ate:
            saldos[conta.id] = ZERO
        else:
            saldos[conta.id] = (
                Decimal(conta.saldo_inicial) + baixas.get(conta.id, ZERO) + movimentos.get(conta.id, ZERO)
            )
    return saldos


async def saldos_das_contas(
    session: AsyncSession, organizacao_id: int, ate: date, contas: list[ContaFinanceira]
) -> dict[int, Decimal]:
    """Lê as baixas e os movimentos de ``contas`` até ``ate`` e devolve o saldo de cada uma."""
    if not contas:
        return {}
    ids = [conta.id for conta in contas]
    sinal = case(
        (LancamentoFinanceiro.tipo == "receber", ParcelaFinanceira.valor_pago), else_=-ParcelaFinanceira.valor_pago
    )
    baixas = {
        conta_id: Decimal(total)
        for conta_id, total in (
            await session.execute(
                select(ParcelaFinanceira.conta_id, func.coalesce(func.sum(sinal), 0))
                .join(LancamentoFinanceiro, LancamentoFinanceiro.id == ParcelaFinanceira.lancamento_id)
                .join(ContaFinanceira, ContaFinanceira.id == ParcelaFinanceira.conta_id)
                .where(
                    ParcelaFinanceira.organizacao_id == organizacao_id,
                    ParcelaFinanceira.conta_id.in_(ids),
                    ParcelaFinanceira.status == "paga",
                    LancamentoFinanceiro.status != "cancelado",
                    ParcelaFinanceira.pago_em >= ContaFinanceira.data_saldo_inicial,
                    ParcelaFinanceira.pago_em <= ate,
                )
                .group_by(ParcelaFinanceira.conta_id)
            )
        ).all()
    }
    movimentos = {
        conta_id: Decimal(total)
        for conta_id, total in (
            await session.execute(
                select(MovimentoContaFinanceira.conta_id, func.coalesce(func.sum(MovimentoContaFinanceira.valor), 0))
                .join(ContaFinanceira, ContaFinanceira.id == MovimentoContaFinanceira.conta_id)
                .where(
                    MovimentoContaFinanceira.organizacao_id == organizacao_id,
                    MovimentoContaFinanceira.conta_id.in_(ids),
                    MovimentoContaFinanceira.data >= ContaFinanceira.data_saldo_inicial,
                    MovimentoContaFinanceira.data <= ate,
                )
                .group_by(MovimentoContaFinanceira.conta_id)
            )
        ).all()
    }
    return calcular_saldos(contas, baixas, movimentos, ate)


async def _contas_da_organizacao(
    session: AsyncSession, organizacao_id: int, apenas_ativas: bool = False
) -> list[ContaFinanceira]:
    consulta = select(ContaFinanceira).where(ContaFinanceira.organizacao_id == organizacao_id)
    if apenas_ativas:
        consulta = consulta.where(ContaFinanceira.ativa.is_(True))
    return list((await session.execute(consulta.order_by(ContaFinanceira.nome, ContaFinanceira.id))).scalars().all())


async def soma_saldos(session: AsyncSession, organizacao_id: int, ate: date) -> tuple[Decimal, int]:
    """Saldo somado das contas ativas em ``ate`` e quantas contas entraram na soma."""
    contas = await _contas_da_organizacao(session, organizacao_id, apenas_ativas=True)
    saldos = await saldos_das_contas(session, organizacao_id, ate, contas)
    return sum(saldos.values(), ZERO), len(contas)


async def conta_ativa(session: AsyncSession, organizacao_id: int, conta_id: int) -> ContaFinanceira:
    conta = (
        await session.execute(
            select(ContaFinanceira).where(
                ContaFinanceira.id == conta_id, ContaFinanceira.organizacao_id == organizacao_id
            )
        )
    ).scalar_one_or_none()
    if conta is None:
        raise HTTPException(404, "Conta não encontrada")
    if not conta.ativa:
        raise HTTPException(422, f"A conta {conta.nome} está desativada")
    return conta


def _serializar(conta: ContaFinanceira, saldo: Decimal) -> dict:
    return {
        "id": conta.id,
        "nome": conta.nome,
        "tipo": conta.tipo,
        "ativa": conta.ativa,
        "saldo_inicial": conta.saldo_inicial,
        "data_saldo_inicial": conta.data_saldo_inicial,
        "saldo_atual": saldo,
    }


async def _nome_em_uso(session: AsyncSession, organizacao_id: int, nome: str, ignorar_id: int | None = None) -> bool:
    consulta = select(ContaFinanceira.id).where(
        ContaFinanceira.organizacao_id == organizacao_id, func.lower(ContaFinanceira.nome) == nome.lower()
    )
    if ignorar_id is not None:
        consulta = consulta.where(ContaFinanceira.id != ignorar_id)
    return (await session.execute(consulta.limit(1))).scalar_one_or_none() is not None


@router.get("/contas")
async def listar_contas(session: SessionDep, usuario: ViewDep) -> dict:
    hoje = hoje_brasil()
    contas = await _contas_da_organizacao(session, usuario.organizacao_id)
    saldos = await saldos_das_contas(session, usuario.organizacao_id, hoje, contas)
    ordenadas = sorted(contas, key=lambda conta: (not conta.ativa, conta.nome.lower(), conta.id))
    ativas = [conta for conta in contas if conta.ativa]
    return {
        "referencia": hoje,
        "itens": [_serializar(conta, saldos[conta.id]) for conta in ordenadas],
        "saldo_total": sum((saldos[conta.id] for conta in ativas), ZERO),
        "contas_ativas": len(ativas),
    }


@router.post("/contas", status_code=201)
async def criar_conta(dados: ContaCreate, request: Request, session: SessionDep, usuario: ManageDep) -> dict:
    hoje = hoje_brasil()
    data = dados.data_saldo_inicial or hoje
    if data > hoje:
        raise HTTPException(422, "A data do saldo inicial não pode ser futura")
    if await _nome_em_uso(session, usuario.organizacao_id, dados.nome):
        raise HTTPException(409, "Já existe uma conta com este nome")
    conta = ContaFinanceira(
        organizacao_id=usuario.organizacao_id,
        nome=dados.nome,
        tipo=dados.tipo,
        saldo_inicial=dados.saldo_inicial,
        data_saldo_inicial=data,
        ativa=True,
        criado_por=usuario.ator,
    )
    session.add(conta)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "Já existe uma conta com este nome") from exc
    _auditar(
        session,
        request,
        usuario,
        "criar_conta",
        f"conta-financeira:{conta.id}",
        {"nome": conta.nome, "saldo_inicial": str(dados.saldo_inicial), "data": str(data)},
    )
    await session.commit()
    return _serializar(conta, Decimal(dados.saldo_inicial))


@router.patch("/contas/{conta_id}")
async def atualizar_conta(
    conta_id: int, dados: ContaUpdate, request: Request, session: SessionDep, usuario: ManageDep
) -> dict:
    conta = (
        await session.execute(
            select(ContaFinanceira).where(
                ContaFinanceira.id == conta_id, ContaFinanceira.organizacao_id == usuario.organizacao_id
            )
        )
    ).scalar_one_or_none()
    if conta is None:
        raise HTTPException(404, "Conta não encontrada")
    alteracoes = dados.model_dump(exclude_unset=True)
    if "nome" in alteracoes:
        nome = (alteracoes["nome"] or "").strip()
        if len(nome) < 2:
            raise HTTPException(422, "Informe o nome da conta")
        if await _nome_em_uso(session, usuario.organizacao_id, nome, ignorar_id=conta.id):
            raise HTTPException(409, "Já existe uma conta com este nome")
        alteracoes["nome"] = nome
    for campo in ("tipo", "ativa"):
        if campo in alteracoes and alteracoes[campo] is None:
            alteracoes.pop(campo)
    anteriores = {campo: getattr(conta, campo) for campo in alteracoes}
    for campo, valor in alteracoes.items():
        setattr(conta, campo, valor)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "Já existe uma conta com este nome") from exc
    _auditar(
        session,
        request,
        usuario,
        "editar_conta",
        f"conta-financeira:{conta.id}",
        {"antes": {k: str(v) for k, v in anteriores.items()}, "depois": {k: str(v) for k, v in alteracoes.items()}},
    )
    saldos = await saldos_das_contas(session, usuario.organizacao_id, hoje_brasil(), [conta])
    await session.commit()
    return _serializar(conta, saldos[conta.id])


@router.post("/contas/transferencias", status_code=201)
async def transferir(dados: TransferenciaCreate, request: Request, session: SessionDep, usuario: ManageDep) -> dict:
    if dados.origem_id == dados.destino_id:
        raise HTTPException(422, "Escolha contas diferentes para a transferência")
    hoje = hoje_brasil()
    if dados.data > hoje:
        raise HTTPException(422, "A data da transferência não pode ser futura")
    origem = await conta_ativa(session, usuario.organizacao_id, dados.origem_id)
    destino = await conta_ativa(session, usuario.organizacao_id, dados.destino_id)
    for conta in (origem, destino):
        if dados.data < conta.data_saldo_inicial:
            raise HTTPException(
                422, f"A data é anterior ao saldo inicial da conta {conta.nome} ({conta.data_saldo_inicial:%d/%m/%Y})"
            )
    identificador = str(uuid.uuid4())
    descricao = (dados.descricao or "").strip()
    session.add_all(
        [
            MovimentoContaFinanceira(
                organizacao_id=usuario.organizacao_id,
                conta_id=origem.id,
                data=dados.data,
                valor=-dados.valor,
                tipo="transferencia",
                transferencia_id=identificador,
                descricao=descricao or f"Transferência para {destino.nome}",
                criado_por=usuario.ator,
            ),
            MovimentoContaFinanceira(
                organizacao_id=usuario.organizacao_id,
                conta_id=destino.id,
                data=dados.data,
                valor=dados.valor,
                tipo="transferencia",
                transferencia_id=identificador,
                descricao=descricao or f"Transferência de {origem.nome}",
                criado_por=usuario.ator,
            ),
        ]
    )
    _auditar(
        session,
        request,
        usuario,
        "transferir",
        f"conta-financeira:{origem.id}",
        {
            "destino_id": destino.id,
            "valor": str(dados.valor),
            "data": str(dados.data),
            "transferencia_id": identificador,
        },
    )
    await session.commit()
    return {"transferencia_id": identificador}


@router.post("/contas/{conta_id}/ajustes", status_code=201)
async def ajustar_saldo(
    conta_id: int, dados: AjusteCreate, request: Request, session: SessionDep, usuario: ApproveDep
) -> dict:
    conta = await conta_ativa(session, usuario.organizacao_id, conta_id)
    if dados.data > hoje_brasil():
        raise HTTPException(422, "A data do ajuste não pode ser futura")
    if dados.data < conta.data_saldo_inicial:
        raise HTTPException(422, f"A data é anterior ao saldo inicial da conta ({conta.data_saldo_inicial:%d/%m/%Y})")
    movimento = MovimentoContaFinanceira(
        organizacao_id=usuario.organizacao_id,
        conta_id=conta.id,
        data=dados.data,
        valor=dados.valor,
        tipo="ajuste",
        descricao=dados.motivo.strip(),
        criado_por=usuario.ator,
    )
    session.add(movimento)
    _auditar(
        session,
        request,
        usuario,
        "ajustar_saldo",
        f"conta-financeira:{conta.id}",
        {"valor": str(dados.valor), "data": str(dados.data), "motivo": dados.motivo.strip()},
    )
    await session.commit()
    return {"status": "ajustada"}


def montar_extrato(saldo_anterior: Decimal, lancamentos: list[dict]) -> dict:
    """Ordena os lançamentos do período e acumula o saldo a partir do saldo anterior.

    Cada item traz ``data``, ``origem`` ("baixa" ou "movimento"), ``id`` e ``valor`` com sinal.
    Num mesmo dia as baixas vêm antes dos movimentos, e dentro de cada grupo pelo id.
    """
    saldo = saldo_anterior
    itens = []
    for item in sorted(lancamentos, key=lambda x: (x["data"], 0 if x["origem"] == "baixa" else 1, x["id"])):
        saldo += item["valor"]
        itens.append({**item, "saldo_apos": saldo})
    entradas = sum((i["valor"] for i in itens if i["valor"] > 0), ZERO)
    saidas = -sum((i["valor"] for i in itens if i["valor"] < 0), ZERO)
    return {
        "saldo_anterior": saldo_anterior,
        "itens": itens,
        "totais": {"entradas": entradas, "saidas": saidas, "saldo_final": saldo},
    }


@router.get("/contas/{conta_id}/extrato")
async def extrato_da_conta(
    conta_id: int,
    session: SessionDep,
    usuario: ViewDep,
    inicio: Annotated[date | None, Query()] = None,
    fim: Annotated[date | None, Query()] = None,
) -> dict:
    conta = (
        await session.execute(
            select(ContaFinanceira).where(
                ContaFinanceira.id == conta_id, ContaFinanceira.organizacao_id == usuario.organizacao_id
            )
        )
    ).scalar_one_or_none()
    if conta is None:
        raise HTTPException(404, "Conta não encontrada")
    fim = fim or hoje_brasil()
    inicio = inicio or fim - timedelta(days=30)
    if inicio > fim:
        raise HTTPException(422, "A data inicial não pode ser depois da final")
    if (fim - inicio).days > MAXIMO_DIAS_EXTRATO:
        raise HTTPException(422, f"O extrato é de no máximo {MAXIMO_DIAS_EXTRATO} dias")
    de = max(inicio, conta.data_saldo_inicial)
    if fim < conta.data_saldo_inicial:
        # Período inteiro antes da abertura da conta: ainda não há saldo.
        anterior = ZERO
    elif inicio <= conta.data_saldo_inicial:
        # O extrato começa no saldo inicial da conta: é dele que o acumulado parte.
        anterior = Decimal(conta.saldo_inicial)
    else:
        saldos = await saldos_das_contas(session, usuario.organizacao_id, inicio - timedelta(days=1), [conta])
        anterior = saldos[conta.id]
    lancamentos: list[dict] = []
    baixas = (
        await session.execute(
            select(
                ParcelaFinanceira.id,
                ParcelaFinanceira.numero,
                ParcelaFinanceira.pago_em,
                ParcelaFinanceira.valor_pago,
                LancamentoFinanceiro.tipo,
                LancamentoFinanceiro.descricao,
            )
            .join(LancamentoFinanceiro, LancamentoFinanceiro.id == ParcelaFinanceira.lancamento_id)
            .where(
                ParcelaFinanceira.organizacao_id == usuario.organizacao_id,
                ParcelaFinanceira.conta_id == conta.id,
                ParcelaFinanceira.status == "paga",
                LancamentoFinanceiro.status != "cancelado",
                ParcelaFinanceira.pago_em >= de,
                ParcelaFinanceira.pago_em <= fim,
            )
        )
    ).all()
    for parcela_id, numero, pago_em, valor_pago, tipo, descricao in baixas:
        valor = Decimal(valor_pago)
        lancamentos.append(
            {
                "origem": "baixa",
                "id": parcela_id,
                "data": pago_em,
                "tipo": "recebimento" if tipo == "receber" else "pagamento",
                "descricao": f"{descricao} (parcela {numero})",
                "valor": valor if tipo == "receber" else -valor,
            }
        )
    movimentos = (
        await session.execute(
            select(
                MovimentoContaFinanceira.id,
                MovimentoContaFinanceira.data,
                MovimentoContaFinanceira.valor,
                MovimentoContaFinanceira.tipo,
                MovimentoContaFinanceira.descricao,
            ).where(
                MovimentoContaFinanceira.organizacao_id == usuario.organizacao_id,
                MovimentoContaFinanceira.conta_id == conta.id,
                MovimentoContaFinanceira.data >= de,
                MovimentoContaFinanceira.data <= fim,
            )
        )
    ).all()
    for movimento_id, data, valor, tipo, descricao in movimentos:
        lancamentos.append(
            {
                "origem": "movimento",
                "id": movimento_id,
                "data": data,
                "tipo": tipo,
                "descricao": descricao,
                "valor": Decimal(valor),
            }
        )
    return {
        "conta": {"id": conta.id, "nome": conta.nome, "tipo": conta.tipo, "ativa": conta.ativa},
        "inicio": inicio,
        "fim": fim,
        **montar_extrato(anterior, lancamentos),
    }


async def variacoes_das_contas(
    session: AsyncSession, organizacao_id: int, inicio: date, fim: date, contas: list[ContaFinanceira]
) -> list[tuple[date, Decimal]]:
    """Mudanças de saldo das ``contas`` entre ``inicio`` e ``fim`` que não vêm de baixas.

    São os saldos iniciais de contas abertas dentro do período e os movimentos (transferências
    e ajustes) a partir da abertura de cada conta. Servem para o fluxo realizado fechar com o
    saldo das contas.
    """
    variacoes = [
        (conta.data_saldo_inicial, Decimal(conta.saldo_inicial))
        for conta in contas
        if inicio <= conta.data_saldo_inicial <= fim and Decimal(conta.saldo_inicial) != 0
    ]
    if not contas:
        return variacoes
    linhas = (
        await session.execute(
            select(MovimentoContaFinanceira.data, MovimentoContaFinanceira.valor)
            .join(ContaFinanceira, ContaFinanceira.id == MovimentoContaFinanceira.conta_id)
            .where(
                MovimentoContaFinanceira.organizacao_id == organizacao_id,
                MovimentoContaFinanceira.conta_id.in_([conta.id for conta in contas]),
                MovimentoContaFinanceira.data >= ContaFinanceira.data_saldo_inicial,
                MovimentoContaFinanceira.data >= inicio,
                MovimentoContaFinanceira.data <= fim,
            )
        )
    ).all()
    return variacoes + [(data, Decimal(valor)) for data, valor in linhas]
