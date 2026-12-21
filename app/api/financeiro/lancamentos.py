import calendar
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.financeiro.comum import (
    PREFIXO_FINANCEIRO,
    ManageDep,
    SessionDep,
    ViewDep,
    _auditar,
    _forma_pagamento,
    _mes_seguinte,
    _parcelar,
    _registrar_historico,
    _serializar,
    _validar_parcelamento,
    _validar_referencias,
)
from app.api.financeiro.schemas import (
    GeracaoTitulosInput,
    LancamentoCreate,
    LancamentoLote,
    LancamentoLoteItem,
    LancamentoUpdate,
)
from app.auth import UsuarioAutenticado
from app.datas import hoje_brasil
from app.models import (
    EmpresaCRM,
    LancamentoFinanceiro,
    ParcelaFinanceira,
)

router = APIRouter(prefix=PREFIXO_FINANCEIRO, tags=["financeiro"])


def _filtros(
    usuario: UsuarioAutenticado,
    tipo: str | None,
    status: str | None,
    inicio: date | None,
    fim: date | None,
    busca: str | None,
    vencidas: bool = False,
):
    itens = [LancamentoFinanceiro.organizacao_id == usuario.organizacao_id]
    if vencidas:
        # Mesma regra do resumo: parcela não paga, vencida antes de hoje (fuso do Brasil),
        # em lançamento não cancelado (inclui lançamentos "parcial").
        itens.extend(
            [
                LancamentoFinanceiro.status != "cancelado",
                ParcelaFinanceira.status != "paga",
                ParcelaFinanceira.vencimento < hoje_brasil(),
            ]
        )
    if tipo:
        itens.append(LancamentoFinanceiro.tipo == tipo)
    if status:
        itens.append(LancamentoFinanceiro.status == status)
    if inicio:
        itens.append(ParcelaFinanceira.vencimento >= inicio)
    if fim:
        itens.append(ParcelaFinanceira.vencimento <= fim)
    if busca:
        termo = f"%{busca.strip()}%"
        itens.append(
            or_(
                LancamentoFinanceiro.descricao.ilike(termo),
                LancamentoFinanceiro.documento.ilike(termo),
                EmpresaCRM.nome.ilike(termo),
            )
        )
    return itens


@router.get("")
async def listar(
    session: SessionDep,
    usuario: ViewDep,
    tipo: Literal["pagar", "receber"] | None = None,
    status: Literal["aberto", "parcial", "pago", "cancelado"] | None = None,
    inicio: date | None = None,
    fim: date | None = None,
    busca: Annotated[str | None, Query(max_length=120)] = None,
    vencidas: bool = False,
    limite: Annotated[int, Query(ge=1, le=200)] = 100,
    deslocamento: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    filtros = _filtros(usuario, tipo, status, inicio, fim, busca, vencidas)
    consulta = (
        select(LancamentoFinanceiro)
        .options(
            selectinload(LancamentoFinanceiro.parcelas),
            selectinload(LancamentoFinanceiro.empresa_registro),
            selectinload(LancamentoFinanceiro.categoria),
            selectinload(LancamentoFinanceiro.forma_pagamento),
        )
        .outerjoin(EmpresaCRM, EmpresaCRM.id == LancamentoFinanceiro.empresa_id)
        .outerjoin(ParcelaFinanceira, ParcelaFinanceira.lancamento_id == LancamentoFinanceiro.id)
        .where(*filtros)
        .distinct()
        .order_by(LancamentoFinanceiro.criado_em.desc(), LancamentoFinanceiro.id.desc())
        .offset(deslocamento)
        .limit(limite)
    )
    itens = (await session.execute(consulta)).scalars().all()
    hoje = hoje_brasil()
    resumo_filtros = [
        ParcelaFinanceira.organizacao_id == usuario.organizacao_id,
        LancamentoFinanceiro.status != "cancelado",
    ]
    if tipo:
        resumo_filtros.append(LancamentoFinanceiro.tipo == tipo)
    todas = (
        await session.execute(
            select(ParcelaFinanceira, LancamentoFinanceiro.tipo).join(LancamentoFinanceiro).where(*resumo_filtros)
        )
    ).all()
    resumo = {
        "receber_aberto": Decimal(0),
        "pagar_aberto": Decimal(0),
        "recebido_mes": Decimal(0),
        "pago_mes": Decimal(0),
        "vencido": Decimal(0),
        "receber_vencido": Decimal(0),
        "pagar_vencido": Decimal(0),
        "vence_hoje": Decimal(0),
        "vence_7_dias": Decimal(0),
        "parcelas_vencidas": 0,
        "parcelas_hoje": 0,
        "parcelas_7_dias": 0,
    }
    for parcela, natureza in todas:
        restante = Decimal(parcela.valor) - Decimal(parcela.valor_pago or 0)
        if parcela.status != "paga":
            resumo[f"{natureza}_aberto"] += restante
            if parcela.vencimento < hoje:
                resumo["vencido"] += restante
                resumo[f"{natureza}_vencido"] += restante
                resumo["parcelas_vencidas"] += 1
            elif parcela.vencimento == hoje:
                resumo["vence_hoje"] += restante
                resumo["parcelas_hoje"] += 1
            elif parcela.vencimento <= hoje + timedelta(days=7):
                resumo["vence_7_dias"] += restante
                resumo["parcelas_7_dias"] += 1
        elif parcela.pago_em and parcela.pago_em.year == hoje.year and parcela.pago_em.month == hoje.month:
            resumo["recebido_mes" if natureza == "receber" else "pago_mes"] += Decimal(parcela.valor_pago)
    return {
        "resumo": {k: int(v) if k.startswith("parcelas_") else float(v) for k, v in resumo.items()},
        "itens": [_serializar(x) for x in itens],
        "total": (
            await session.execute(
                select(func.count(func.distinct(LancamentoFinanceiro.id)))
                .select_from(LancamentoFinanceiro)
                .outerjoin(EmpresaCRM, EmpresaCRM.id == LancamentoFinanceiro.empresa_id)
                .outerjoin(ParcelaFinanceira, ParcelaFinanceira.lancamento_id == LancamentoFinanceiro.id)
                .where(*filtros)
            )
        ).scalar_one(),
        "limite": limite,
        "deslocamento": deslocamento,
    }


async def _criar_lancamento_individual(
    session: AsyncSession,
    usuario: UsuarioAutenticado,
    tipo: str,
    dados: LancamentoCreate | LancamentoLoteItem,
    competencia: date,
    conta_contabil_id: int | None = None,
) -> LancamentoFinanceiro:
    """Núcleo de criação de um lançamento (validação + parcelas), compartilhado
    entre o formulário único (/lancamentos) e a grade em lote
    (/lancamentos/lote, pedido do usuário 22/09/2026)."""
    await _validar_referencias(session, usuario, tipo, dados.empresa_id, dados.categoria_id, conta_contabil_id)
    forma = await _forma_pagamento(session, usuario, dados.forma_pagamento_id)
    _validar_parcelamento(forma, dados.quantidade_parcelas)
    lancamento = LancamentoFinanceiro(
        organizacao_id=usuario.organizacao_id,
        empresa_id=dados.empresa_id,
        categoria_id=dados.categoria_id,
        conta_contabil_id=conta_contabil_id,
        forma_pagamento_id=dados.forma_pagamento_id,
        tipo=tipo,
        descricao=dados.descricao.strip(),
        documento=(dados.documento or "").strip() or None,
        competencia=competencia,
        valor_total=dados.valor_total,
        observacoes=(dados.observacoes or "").strip() or None,
        criado_por_id=usuario.id,
        criado_por=usuario.ator,
    )
    session.add(lancamento)
    await session.flush()
    for indice, valor in enumerate(_parcelar(dados.valor_total, dados.quantidade_parcelas)):
        session.add(
            ParcelaFinanceira(
                organizacao_id=usuario.organizacao_id,
                lancamento_id=lancamento.id,
                numero=indice + 1,
                vencimento=_mes_seguinte(dados.primeiro_vencimento, indice),
                valor=valor,
                valor_pago=Decimal(0),
            )
        )
    return lancamento


@router.post("/lancamentos", status_code=201)
async def criar_lancamento(dados: LancamentoCreate, request: Request, session: SessionDep, usuario: ManageDep) -> dict:
    lancamento = await _criar_lancamento_individual(
        session, usuario, dados.tipo, dados, dados.competencia, dados.conta_contabil_id
    )
    _registrar_historico(
        session,
        usuario,
        lancamento.id,
        "criacao",
        "Lançamento criado",
        {
            "tipo": dados.tipo,
            "valor": str(dados.valor_total),
            "parcelas": dados.quantidade_parcelas,
        },
    )
    _auditar(
        session,
        request,
        usuario,
        "criar_lancamento",
        f"lancamento-financeiro:{lancamento.id}",
        {
            "tipo": dados.tipo,
            "valor": str(dados.valor_total),
            "parcelas": dados.quantidade_parcelas,
        },
    )
    await session.commit()
    return {"id": lancamento.id, "status": "criado"}


@router.put("/lancamentos/{lancamento_id}")
async def editar_lancamento(
    lancamento_id: int,
    dados: LancamentoUpdate,
    request: Request,
    session: SessionDep,
    usuario: ManageDep,
) -> dict:
    lancamento = (
        await session.execute(
            select(LancamentoFinanceiro)
            .options(selectinload(LancamentoFinanceiro.parcelas))
            .where(
                LancamentoFinanceiro.id == lancamento_id,
                LancamentoFinanceiro.organizacao_id == usuario.organizacao_id,
            )
            .with_for_update(of=LancamentoFinanceiro)
        )
    ).scalar_one_or_none()
    if not lancamento:
        raise HTTPException(404, "Lançamento não encontrado")
    if lancamento.status == "cancelado":
        raise HTTPException(409, "Lançamento cancelado não pode ser alterado")

    await _validar_referencias(
        session, usuario, lancamento.tipo, dados.empresa_id, dados.categoria_id, dados.conta_contabil_id
    )
    forma = await _forma_pagamento(session, usuario, dados.forma_pagamento_id)
    _validar_parcelamento(forma, dados.quantidade_parcelas)
    parcelas_pagas = any(parcela.status == "paga" for parcela in lancamento.parcelas)
    estrutura_alterada = (
        Decimal(lancamento.valor_total) != dados.valor_total
        or len(lancamento.parcelas) != dados.quantidade_parcelas
        or not lancamento.parcelas
        or lancamento.parcelas[0].vencimento != dados.primeiro_vencimento
    )
    if parcelas_pagas and estrutura_alterada:
        raise HTTPException(
            409,
            "Valor, quantidade e vencimentos não podem mudar após uma baixa; estorne primeiro",
        )

    anterior = {
        "descricao": lancamento.descricao,
        "valor_total": str(lancamento.valor_total),
        "parcelas": len(lancamento.parcelas),
    }
    lancamento.descricao = dados.descricao.strip()
    lancamento.documento = (dados.documento or "").strip() or None
    lancamento.competencia = dados.competencia
    lancamento.empresa_id = dados.empresa_id
    lancamento.categoria_id = dados.categoria_id
    lancamento.conta_contabil_id = dados.conta_contabil_id
    lancamento.forma_pagamento_id = dados.forma_pagamento_id
    lancamento.observacoes = (dados.observacoes or "").strip() or None
    lancamento.atualizado_em = datetime.now(UTC)

    if estrutura_alterada:
        lancamento.valor_total = dados.valor_total
        parcelas_atuais = list(lancamento.parcelas)
        novos_valores = _parcelar(dados.valor_total, dados.quantidade_parcelas)
        for indice, valor in enumerate(novos_valores):
            if indice < len(parcelas_atuais):
                parcela = parcelas_atuais[indice]
                parcela.numero = indice + 1
                parcela.vencimento = _mes_seguinte(dados.primeiro_vencimento, indice)
                parcela.valor = valor
                parcela.valor_pago = Decimal(0)
                parcela.status = "aberta"
                parcela.pago_em = None
                parcela.forma_pagamento = None
                parcela.observacoes_baixa = None
            else:
                lancamento.parcelas.append(
                    ParcelaFinanceira(
                        organizacao_id=usuario.organizacao_id,
                        numero=indice + 1,
                        vencimento=_mes_seguinte(dados.primeiro_vencimento, indice),
                        valor=valor,
                        valor_pago=Decimal(0),
                    )
                )
        for parcela in parcelas_atuais[len(novos_valores) :]:
            lancamento.parcelas.remove(parcela)
            await session.delete(parcela)
        lancamento.status = "aberto"

    _registrar_historico(
        session,
        usuario,
        lancamento.id,
        "edicao",
        "Lançamento atualizado",
        {
            "anterior": anterior,
            "valor_total": str(dados.valor_total),
            "parcelas": dados.quantidade_parcelas,
        },
    )
    _auditar(
        session,
        request,
        usuario,
        "editar_lancamento",
        f"lancamento-financeiro:{lancamento.id}",
        {
            "anterior": anterior,
            "novo": {
                "descricao": lancamento.descricao,
                "valor_total": str(dados.valor_total),
                "parcelas": dados.quantidade_parcelas,
            },
        },
    )
    await session.commit()
    return {"id": lancamento.id, "status": "atualizado"}


def _datas_geracao_titulos(dados: GeracaoTitulosInput, quantidade: int) -> list[date]:
    if dados.regra_vencimento == "dia_fixo":
        if dados.dia_fixo is None:
            raise HTTPException(422, "Informe o dia fixo de vencimento")
        datas = []
        for indice in range(quantidade):
            mes = _mes_seguinte(dados.primeiro_vencimento.replace(day=1), indice)
            datas.append(
                dados.primeiro_vencimento
                if indice == 0
                else date(mes.year, mes.month, min(dados.dia_fixo, calendar.monthrange(mes.year, mes.month)[1]))
            )
        return datas
    if dados.intervalo_dias is None:
        raise HTTPException(422, "Informe o intervalo em dias")
    return [dados.primeiro_vencimento + timedelta(days=dados.intervalo_dias * indice) for indice in range(quantidade)]


def _quantidade_geracao_titulos(dados: GeracaoTitulosInput) -> int:
    if dados.modo_valor == "total":
        if dados.quantidade_parcelas is None:
            raise HTTPException(422, "Informe a quantidade de parcelas para dividir o valor total")
        return dados.quantidade_parcelas
    if dados.duracao_meses is None:
        raise HTTPException(422, "Informe a duração em meses para gerar títulos pelo valor de cada título")
    if dados.regra_vencimento == "dia_fixo":
        return dados.duracao_meses
    if dados.intervalo_dias is None:
        raise HTTPException(422, "Informe o intervalo em dias")
    horizonte = _mes_seguinte(dados.primeiro_vencimento, dados.duracao_meses)
    dias_no_periodo = (horizonte - dados.primeiro_vencimento - timedelta(days=1)).days
    return max(0, dias_no_periodo // dados.intervalo_dias + 1)


@router.post("/lancamentos/gerar", status_code=201)
async def gerar_titulos_recorrentes(
    dados: GeracaoTitulosInput, request: Request, session: SessionDep, usuario: ManageDep
) -> dict:
    """Gera títulos independentes em uma única transação, com datas e conta
    contábil explícitas. A chave torna reenvios idempotentes após timeout."""
    quantidade = _quantidade_geracao_titulos(dados)
    if not 1 <= quantidade <= 120:
        raise HTTPException(
            422, "A regra escolhida geraria mais de 120 títulos; reduza a duração ou aumente o intervalo"
        )
    valores = _parcelar(dados.valor, quantidade) if dados.modo_valor == "total" else [dados.valor] * quantidade
    vencimentos = _datas_geracao_titulos(dados, quantidade)
    chaves = [f"geracao-financeira:{dados.chave_requisicao}:{indice + 1}" for indice in range(quantidade)]
    existentes = (
        (
            await session.execute(
                select(LancamentoFinanceiro.id).where(
                    LancamentoFinanceiro.organizacao_id == usuario.organizacao_id,
                    LancamentoFinanceiro.idempotency_key.in_(chaves),
                )
            )
        )
        .scalars()
        .all()
    )
    if existentes:
        if len(existentes) == len(chaves):
            return {"criados": 0, "ids": list(existentes), "idempotente": True}
        raise HTTPException(409, "Geração anterior incompleta; revise o financeiro antes de tentar novamente")

    itens_criados: list[LancamentoFinanceiro] = []
    for indice, (valor, vencimento, chave) in enumerate(zip(valores, vencimentos, chaves, strict=True), start=1):
        item = LancamentoLoteItem(
            descricao=f"{dados.descricao.strip()} ({indice}/{quantidade})",
            competencia=vencimento.replace(day=1),
            valor_total=valor,
            primeiro_vencimento=vencimento,
            quantidade_parcelas=1,
            empresa_id=dados.empresa_id,
            categoria_id=dados.categoria_id,
            conta_contabil_id=dados.conta_contabil_id,
        )
        lancamento = await _criar_lancamento_individual(
            session, usuario, dados.tipo, item, item.competencia, dados.conta_contabil_id
        )
        lancamento.idempotency_key = chave
        itens_criados.append(lancamento)
        _registrar_historico(
            session,
            usuario,
            lancamento.id,
            "criacao",
            "Título gerado pela ferramenta de recorrência",
            {
                "tipo": dados.tipo,
                "valor": str(valor),
                "vencimento": vencimento.isoformat(),
                "conta_contabil_id": dados.conta_contabil_id,
            },
        )
    _auditar(
        session,
        request,
        usuario,
        "gerar_titulos_recorrentes",
        "lancamento-financeiro:geracao",
        {
            "tipo": dados.tipo,
            "quantidade": len(itens_criados),
            "modo_valor": dados.modo_valor,
            "quantidade_parcelas": dados.quantidade_parcelas,
            "duracao_meses": dados.duracao_meses,
            "conta_contabil_id": dados.conta_contabil_id,
            "chave_requisicao": dados.chave_requisicao,
        },
    )
    await session.commit()
    return {"criados": len(itens_criados), "ids": [item.id for item in itens_criados], "idempotente": False}


@router.post("/lancamentos/lote", status_code=201)
async def criar_lancamentos_lote(
    dados: LancamentoLote, request: Request, session: SessionDep, usuario: ManageDep
) -> dict:
    """Grade estilo Excel (pedido do usuário 22/09/2026): cria vários
    lançamentos de uma vez a partir de linhas digitadas na própria tela,
    tolerante a erro por linha (mesmo padrão de importar_lancamentos)."""
    criados: list[int] = []
    erros: list[str] = []
    for indice, item in enumerate(dados.itens, start=1):
        competencia = item.competencia or item.primeiro_vencimento.replace(day=1)
        try:
            lancamento = await _criar_lancamento_individual(
                session, usuario, dados.tipo, item, competencia, item.conta_contabil_id
            )
        except HTTPException as erro:
            erros.append(f"Linha {indice}: {erro.detail}")
            continue
        _registrar_historico(
            session,
            usuario,
            lancamento.id,
            "criacao",
            "Lançamento criado via grade em lote",
            {"tipo": dados.tipo, "valor": str(item.valor_total), "parcelas": item.quantidade_parcelas},
        )
        criados.append(lancamento.id)

    resultado = {
        "total_linhas": len(dados.itens),
        "criados": len(criados),
        "erros": len(erros),
        "exemplos_erros": erros[:20],
        "ids": criados,
    }
    _auditar(
        session,
        request,
        usuario,
        "criar_lote_lanc",
        "lancamento-financeiro:lote",
        {"tipo": dados.tipo, "criados": len(criados), "erros": len(erros)},
    )
    await session.commit()
    return resultado
