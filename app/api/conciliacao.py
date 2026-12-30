"""Conciliação bancária -- achado FASE7-3 da auditoria (04/09/2026): não
existia nenhum jeito de confrontar o extrato do banco contra os
lançamentos financeiros internos.

Fluxo: importa um extrato OFX (app/ofx.py) ou CSV (app/extrato_csv.py) -> cada transação é casada
automaticamente com uma ParcelaFinanceira já paga (mesmo valor, data de
pagamento numa janela de ±3 dias, ainda não conciliada com outra transação).
Crédito casa com conta a receber e débito com conta a pagar: o tipo do
lançamento tem de bater com o sentido do dinheiro. Só concilia sozinho quando
há exatamente UMA correspondência; ambíguo ou sem correspondência fica
"pendente" para revisão manual, onde ``/sugestoes`` lista as parcelas
candidatas com uma pontuação (valor, data e descrição) para a pessoa escolher.

Antes de importar, ``/importar/previa`` lê o arquivo sem gravar nada e mostra o que entraria
(novas, já existentes, linhas com erro). O SHA-256 do arquivo fica no extrato: importar o mesmo
arquivo de novo é recusado com a data e quem importou antes.

Também é possível desfazer uma conciliação, ignorar com motivo e reabrir uma
transação ignorada; o motivo e quem agiu ficam na auditoria.
"""

import hashlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import UsuarioAutenticado, exigir_permissao, hash_ip
from app.database import get_session
from app.datas import hoje_brasil
from app.extrato_csv import CsvInvalidoError, parsear_csv
from app.models import EventoAuditoria, ExtratoBancario, LancamentoFinanceiro, ParcelaFinanceira, TransacaoBancaria
from app.ofx import OfxInvalidoError, TransacaoOfx, parsear_ofx
from app.proxy import cliente_ip

router = APIRouter(prefix="/v1/admin/financeiro/conciliacao", tags=["financeiro"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]
ViewDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("finance.view"))]
ManageDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("finance.manage"))]

TAMANHO_MAXIMO_OFX = 5_000_000
JANELA_DIAS_CONCILIACAO = 3


# Janela e tolerância usadas só para sugerir candidatas à conciliação manual.
JANELA_SUGESTAO_DIAS = 10
TOLERANCIA_VALOR_SUGESTAO = Decimal("0.02")


class ConciliarManualInput(BaseModel):
    parcela_id: int = Field(ge=1)


class MotivoInput(BaseModel):
    motivo: str | None = Field(default=None, max_length=300)


def tipo_lancamento_esperado(tipo_transacao: str) -> str:
    """Crédito no extrato é dinheiro que entrou (conta a receber); débito é o que saiu (conta a pagar)."""
    return "receber" if tipo_transacao == "credito" else "pagar"


def _palavras(texto: str) -> set[str]:
    return {p for p in "".join(c.lower() if c.isalnum() else " " for c in texto or "").split() if len(p) >= 4}


def pontuar(
    valor_transacao: Decimal,
    data_transacao: date,
    descricao_transacao: str,
    valor_pago: Decimal,
    pago_em: date,
    descricao_lancamento: str,
) -> int | None:
    """Pontuação de 0 a 100 de uma parcela paga como par de uma transação do extrato.

    Valor idêntico dá 70; valor até 2% diferente dá 30 (candidata a conciliar com diferença);
    acima disso não é candidata (None). Data do pagamento: mesmo dia +30, até 1 dia +20, até 3 dias +10.
    Palavra de 4+ letras da descrição do lançamento presente no extrato: +10 (máximo 100).
    """
    if valor_transacao == valor_pago:
        pontos = 70
    elif valor_transacao > 0 and abs(valor_pago - valor_transacao) / valor_transacao <= TOLERANCIA_VALOR_SUGESTAO:
        pontos = 30
    else:
        return None
    distancia = abs((pago_em - data_transacao).days)
    pontos += 30 if distancia == 0 else 20 if distancia <= 1 else 10 if distancia <= 3 else 0
    if _palavras(descricao_lancamento) & _palavras(descricao_transacao):
        pontos += 10
    return min(pontos, 100)


def _auditar(
    session: AsyncSession, request: Request, usuario: UsuarioAutenticado, acao: str, recurso: str, detalhes: dict
) -> None:
    session.add(
        EventoAuditoria(
            organizacao_id=usuario.organizacao_id,
            actor_id=usuario.id,
            ator=usuario.ator,
            acao=acao[:20],
            recurso=recurso[:180],
            sucesso=True,
            status_http=200,
            ip_hash=hash_ip(cliente_ip(request)),
            detalhes=detalhes,
        )
    )


async def _tentar_conciliar_automaticamente(
    session: AsyncSession, organizacao_id: int, transacao: TransacaoBancaria
) -> None:
    candidatas = (
        (
            await session.execute(
                select(ParcelaFinanceira.id)
                .join(LancamentoFinanceiro, LancamentoFinanceiro.id == ParcelaFinanceira.lancamento_id)
                .where(
                    ParcelaFinanceira.organizacao_id == organizacao_id,
                    LancamentoFinanceiro.tipo == tipo_lancamento_esperado(transacao.tipo),
                    LancamentoFinanceiro.status != "cancelado",
                    ParcelaFinanceira.status == "paga",
                    ParcelaFinanceira.valor_pago == transacao.valor,
                    ParcelaFinanceira.pago_em >= transacao.data - timedelta(days=JANELA_DIAS_CONCILIACAO),
                    ParcelaFinanceira.pago_em <= transacao.data + timedelta(days=JANELA_DIAS_CONCILIACAO),
                )
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    # Buscar os vínculos depois de adquirir os locks das parcelas. Outra
    # importação/manual que concorra pela mesma parcela termina primeiro e
    # passa a ser visível nesta consulta antes de decidirmos o vínculo.
    ja_vinculadas = (
        set(
            (
                await session.execute(
                    select(TransacaoBancaria.parcela_id).where(
                        TransacaoBancaria.organizacao_id == organizacao_id,
                        TransacaoBancaria.parcela_id.in_(candidatas),
                        TransacaoBancaria.status == "conciliada",
                        TransacaoBancaria.id != transacao.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        if candidatas
        else set()
    )
    disponiveis = [pid for pid in candidatas if pid not in ja_vinculadas]
    if len(disponiveis) == 1:
        transacao.parcela_id = disponiveis[0]
        transacao.status = "conciliada"
        transacao.conciliado_em = datetime.now(UTC)
        transacao.conciliado_por = "sistema (automático)"


@dataclass(slots=True)
class LeituraExtrato:
    nome: str
    formato: str  # "ofx" | "csv"
    hash: str
    transacoes: list[TransacaoOfx]
    erros: list[tuple[int, str]]


async def _ler_extrato(arquivo: UploadFile) -> LeituraExtrato:
    # Lê no máximo um byte além do limite para que o próprio limite proteja
    # memória, em vez de verificar o tamanho apenas depois do upload inteiro.
    conteudo = await arquivo.read(TAMANHO_MAXIMO_OFX + 1)
    if len(conteudo) > TAMANHO_MAXIMO_OFX:
        raise HTTPException(413, "Arquivo maior que 5 MB.")
    nome = arquivo.filename or "extrato"
    try:
        if nome.lower().endswith((".csv", ".txt")):
            leitura = parsear_csv(conteudo)
            return LeituraExtrato(nome, "csv", hashlib.sha256(conteudo).hexdigest(), leitura.transacoes, leitura.erros)
        texto = conteudo.decode("utf-8", errors="ignore")
        return LeituraExtrato(nome, "ofx", hashlib.sha256(conteudo).hexdigest(), parsear_ofx(texto), [])
    except (OfxInvalidoError, CsvInvalidoError) as exc:
        raise HTTPException(422, str(exc)) from exc


async def _extrato_com_hash(session: AsyncSession, organizacao_id: int, hash_arquivo: str) -> ExtratoBancario | None:
    return (
        await session.execute(
            select(ExtratoBancario).where(
                ExtratoBancario.organizacao_id == organizacao_id, ExtratoBancario.hash_arquivo == hash_arquivo
            )
        )
    ).scalar_one_or_none()


def _aviso_ja_importado(extrato: ExtratoBancario) -> str:
    quando = extrato.criado_em.astimezone(UTC).strftime("%d/%m/%Y") if extrato.criado_em else "antes"
    return f"Este arquivo já foi importado em {quando} por {extrato.importado_por} ({extrato.nome_arquivo})."


AMOSTRA_PREVIA = 50
ERROS_PREVIA = 20


@router.post("/importar/previa")
async def previa_importacao(session: SessionDep, usuario: ManageDep, arquivo: UploadFile) -> dict:
    """Lê o extrato e mostra o que seria importado, sem gravar nada."""
    leitura = await _ler_extrato(arquivo)
    anterior = await _extrato_com_hash(session, usuario.organizacao_id, leitura.hash)
    fitids = [item.fitid for item in leitura.transacoes]
    existentes = (
        set(
            (
                await session.execute(
                    select(TransacaoBancaria.fitid).where(
                        TransacaoBancaria.organizacao_id == usuario.organizacao_id,
                        TransacaoBancaria.fitid.in_(fitids),
                    )
                )
            )
            .scalars()
            .all()
        )
        if fitids
        else set()
    )
    datas = [item.data for item in leitura.transacoes]
    return {
        "formato": leitura.formato,
        "nome_arquivo": leitura.nome,
        "ja_importado": _aviso_ja_importado(anterior) if anterior else None,
        "total": len(leitura.transacoes),
        "novas": sum(1 for item in leitura.transacoes if item.fitid not in existentes),
        "duplicadas": sum(1 for item in leitura.transacoes if item.fitid in existentes),
        "creditos": sum((item.valor for item in leitura.transacoes if item.valor > 0), Decimal(0)),
        "debitos": -sum((item.valor for item in leitura.transacoes if item.valor < 0), Decimal(0)),
        "inicio": min(datas),
        "fim": max(datas),
        "erros_total": len(leitura.erros),
        "erros": [{"linha": linha, "motivo": motivo} for linha, motivo in leitura.erros[:ERROS_PREVIA]],
        "amostra": [
            {
                "data": item.data,
                "valor": abs(item.valor),
                "tipo": item.tipo,
                "descricao": item.descricao,
                "duplicada": item.fitid in existentes,
            }
            for item in leitura.transacoes[:AMOSTRA_PREVIA]
        ],
    }


@router.post("/importar", status_code=201)
async def importar_extrato(request: Request, session: SessionDep, usuario: ManageDep, arquivo: UploadFile) -> dict:
    leitura = await _ler_extrato(arquivo)

    extrato = ExtratoBancario(
        organizacao_id=usuario.organizacao_id,
        nome_arquivo=leitura.nome[:255],
        hash_arquivo=leitura.hash,
        importado_por=usuario.ator,
    )
    session.add(extrato)
    try:
        await session.flush()
    except IntegrityError as exc:
        # A unicidade (organização, hash) também protege duas importações simultâneas do mesmo arquivo.
        await session.rollback()
        anterior = await _extrato_com_hash(session, usuario.organizacao_id, leitura.hash)
        raise HTTPException(
            409, _aviso_ja_importado(anterior) if anterior else "Este arquivo já foi importado."
        ) from exc

    fitids_existentes = set(
        (
            await session.execute(
                select(TransacaoBancaria.fitid).where(TransacaoBancaria.organizacao_id == usuario.organizacao_id)
            )
        )
        .scalars()
        .all()
    )
    importadas, duplicadas, conciliadas = 0, 0, 0
    for item in leitura.transacoes:
        if item.fitid in fitids_existentes:
            duplicadas += 1
            continue
        transacao = TransacaoBancaria(
            organizacao_id=usuario.organizacao_id,
            extrato_id=extrato.id,
            fitid=item.fitid,
            data=item.data,
            valor=abs(item.valor),
            tipo=item.tipo,
            descricao=item.descricao,
        )
        session.add(transacao)
        await session.flush()
        await _tentar_conciliar_automaticamente(session, usuario.organizacao_id, transacao)
        if transacao.status == "conciliada":
            conciliadas += 1
        importadas += 1
        fitids_existentes.add(item.fitid)

    extrato.total_transacoes = importadas
    resultado = {
        "extrato_id": extrato.id,
        "formato": leitura.formato,
        "importadas": importadas,
        "duplicadas": duplicadas,
        "conciliadas_automaticamente": conciliadas,
        "linhas_ignoradas": len(leitura.erros),
    }
    _auditar(session, request, usuario, "importar_extrato", f"extrato-bancario:{extrato.id}", resultado)
    await session.commit()
    return resultado


@router.get("")
async def listar_transacoes(
    session: SessionDep,
    usuario: ViewDep,
    status_transacao: Annotated[str | None, Query(alias="status")] = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    filtros = [TransacaoBancaria.organizacao_id == usuario.organizacao_id]
    if status_transacao:
        filtros.append(TransacaoBancaria.status == status_transacao)
    total = (await session.execute(select(func.count(TransacaoBancaria.id)).where(*filtros))).scalar_one()
    itens = (
        (
            await session.execute(
                select(TransacaoBancaria)
                .where(*filtros)
                .order_by(TransacaoBancaria.data.desc(), TransacaoBancaria.id.desc())
                .limit(limite)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return {
        "itens": [
            {
                "id": t.id,
                "data": t.data,
                "valor": str(t.valor),
                "tipo": t.tipo,
                "descricao": t.descricao,
                "status": t.status,
                "parcela_id": t.parcela_id,
                "conciliado_por": t.conciliado_por,
                "conciliado_em": t.conciliado_em,
            }
            for t in itens
        ],
        "total": total,
        "limite": limite,
        "offset": offset,
        "proximo_offset": offset + limite if offset + limite < total else None,
    }


@router.post("/{transacao_id}/conciliar")
async def conciliar_manualmente(
    transacao_id: int, dados: ConciliarManualInput, request: Request, session: SessionDep, usuario: ManageDep
) -> dict:
    transacao = (
        await session.execute(
            select(TransacaoBancaria)
            .where(TransacaoBancaria.id == transacao_id, TransacaoBancaria.organizacao_id == usuario.organizacao_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if transacao is None:
        raise HTTPException(404, "Transação não encontrada")
    if transacao.status == "conciliada":
        raise HTTPException(409, "Transação já está conciliada")
    parcela = (
        await session.execute(
            select(ParcelaFinanceira)
            .where(ParcelaFinanceira.id == dados.parcela_id, ParcelaFinanceira.organizacao_id == usuario.organizacao_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if parcela is None:
        raise HTTPException(404, "Parcela não encontrada")
    if parcela.status != "paga":
        raise HTTPException(422, "Somente parcelas pagas podem ser conciliadas")
    if Decimal(parcela.valor_pago or 0) != Decimal(transacao.valor):
        raise HTTPException(
            422,
            f"Valor da parcela ({parcela.valor_pago}) diverge do valor da transação ({transacao.valor}) -- "
            "confira antes de forçar a conciliação manual.",
        )
    esperado = tipo_lancamento_esperado(transacao.tipo)
    tipo_parcela = (
        await session.execute(
            select(LancamentoFinanceiro.tipo).where(
                LancamentoFinanceiro.id == parcela.lancamento_id,
                LancamentoFinanceiro.organizacao_id == usuario.organizacao_id,
            )
        )
    ).scalar_one_or_none()
    if tipo_parcela != esperado:
        raise HTTPException(
            422,
            "Crédito só concilia com parcela de conta a receber e débito com parcela de conta a pagar.",
        )
    vinculada = (
        await session.execute(
            select(TransacaoBancaria.id).where(
                TransacaoBancaria.organizacao_id == usuario.organizacao_id,
                TransacaoBancaria.parcela_id == parcela.id,
                TransacaoBancaria.status == "conciliada",
                TransacaoBancaria.id != transacao.id,
            )
        )
    ).scalar_one_or_none()
    if vinculada is not None:
        raise HTTPException(409, "A parcela já está vinculada a outra transação conciliada")
    transacao.parcela_id = parcela.id
    transacao.status = "conciliada"
    transacao.conciliado_em = datetime.now(UTC)
    transacao.conciliado_por = usuario.ator
    _auditar(
        session,
        request,
        usuario,
        "conciliar_manual",
        f"transacao-bancaria:{transacao.id}",
        {"parcela_id": parcela.id},
    )
    await session.commit()
    return {"status": "conciliada"}


@router.post("/{transacao_id}/ignorar")
async def ignorar_transacao(
    transacao_id: int,
    request: Request,
    session: SessionDep,
    usuario: ManageDep,
    dados: MotivoInput | None = None,
) -> dict:
    transacao = (
        await session.execute(
            select(TransacaoBancaria).where(
                TransacaoBancaria.id == transacao_id, TransacaoBancaria.organizacao_id == usuario.organizacao_id
            )
        )
    ).scalar_one_or_none()
    if transacao is None:
        raise HTTPException(404, "Transação não encontrada")
    if transacao.status == "conciliada":
        raise HTTPException(409, "Transação já está conciliada -- desconcilie antes de ignorar, se necessário")
    transacao.status = "ignorada"
    motivo = (dados.motivo or "").strip() if dados else ""
    _auditar(
        session, request, usuario, "ignorar_transacao", f"transacao-bancaria:{transacao.id}", {"motivo": motivo or None}
    )
    await session.commit()
    return {"status": "ignorada"}


@router.post("/{transacao_id}/reabrir")
async def reabrir_transacao(transacao_id: int, request: Request, session: SessionDep, usuario: ManageDep) -> dict:
    transacao = (
        await session.execute(
            select(TransacaoBancaria).where(
                TransacaoBancaria.id == transacao_id, TransacaoBancaria.organizacao_id == usuario.organizacao_id
            )
        )
    ).scalar_one_or_none()
    if transacao is None:
        raise HTTPException(404, "Transação não encontrada")
    if transacao.status != "ignorada":
        raise HTTPException(409, "Só é possível reabrir uma transação ignorada")
    transacao.status = "pendente"
    _auditar(session, request, usuario, "reabrir_transacao", f"transacao-bancaria:{transacao.id}", {})
    await session.commit()
    return {"status": "pendente"}


@router.post("/{transacao_id}/desconciliar")
async def desconciliar_transacao(
    transacao_id: int,
    request: Request,
    session: SessionDep,
    usuario: ManageDep,
    dados: MotivoInput | None = None,
) -> dict:
    transacao = (
        await session.execute(
            select(TransacaoBancaria)
            .where(TransacaoBancaria.id == transacao_id, TransacaoBancaria.organizacao_id == usuario.organizacao_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if transacao is None:
        raise HTTPException(404, "Transação não encontrada")
    if transacao.status != "conciliada":
        raise HTTPException(409, "Só é possível desfazer a conciliação de uma transação conciliada")
    parcela_anterior = transacao.parcela_id
    transacao.status = "pendente"
    transacao.parcela_id = None
    transacao.conciliado_em = None
    transacao.conciliado_por = None
    motivo = (dados.motivo or "").strip() if dados else ""
    _auditar(
        session,
        request,
        usuario,
        "desconciliar",
        f"transacao-bancaria:{transacao.id}",
        {"parcela_id": parcela_anterior, "motivo": motivo or None},
    )
    await session.commit()
    return {"status": "pendente"}


@router.get("/resumo")
async def resumo_conciliacao(
    session: SessionDep,
    usuario: ViewDep,
    inicio: date | None = None,
    fim: date | None = None,
) -> dict:
    """Quanto do extrato do período já foi conciliado, por status e por sentido (crédito/débito)."""
    fim = fim or hoje_brasil()
    inicio = inicio or fim - timedelta(days=30)
    if inicio > fim:
        raise HTTPException(422, "A data inicial não pode ser depois da final")
    linhas = (
        await session.execute(
            select(
                TransacaoBancaria.status,
                TransacaoBancaria.tipo,
                func.count(TransacaoBancaria.id),
                func.coalesce(func.sum(TransacaoBancaria.valor), 0),
            )
            .where(
                TransacaoBancaria.organizacao_id == usuario.organizacao_id,
                TransacaoBancaria.data >= inicio,
                TransacaoBancaria.data <= fim,
            )
            .group_by(TransacaoBancaria.status, TransacaoBancaria.tipo)
        )
    ).all()
    return resumir(linhas, inicio, fim)


def resumir(linhas: list, inicio: date, fim: date) -> dict:
    """Agrega (status, tipo, quantidade, valor) em totais por status e percentual conciliado.

    O percentual ignora as transações ignoradas (não precisam de par): conciliadas / (conciliadas + pendentes).
    """
    zero = {"quantidade": 0, "valor": Decimal(0)}
    por_status = {
        nome: {"quantidade": 0, "valor": Decimal(0), "credito": dict(zero), "debito": dict(zero)}
        for nome in ("pendente", "conciliada", "ignorada")
    }
    for status, tipo, quantidade, valor in linhas:
        if status not in por_status or tipo not in ("credito", "debito"):
            continue
        por_status[status]["quantidade"] += int(quantidade)
        por_status[status]["valor"] += Decimal(valor)
        por_status[status][tipo] = {"quantidade": int(quantidade), "valor": Decimal(valor)}
    conciliadas, pendentes = por_status["conciliada"]["quantidade"], por_status["pendente"]["quantidade"]
    base = conciliadas + pendentes
    return {
        "inicio": inicio,
        "fim": fim,
        "por_status": por_status,
        "total": sum(item["quantidade"] for item in por_status.values()),
        "percentual_conciliado": round(conciliadas * 100 / base, 1) if base else None,
    }


@router.get("/{transacao_id}/sugestoes")
async def sugerir_parcelas(transacao_id: int, session: SessionDep, usuario: ViewDep) -> dict:
    """Parcelas pagas que podem ser o par desta transação, da mais para a menos provável."""
    transacao = (
        await session.execute(
            select(TransacaoBancaria).where(
                TransacaoBancaria.id == transacao_id, TransacaoBancaria.organizacao_id == usuario.organizacao_id
            )
        )
    ).scalar_one_or_none()
    if transacao is None:
        raise HTTPException(404, "Transação não encontrada")
    if transacao.status != "pendente":
        return {"transacao_id": transacao.id, "ambigua": False, "sugestoes": []}
    ja_conciliadas = select(TransacaoBancaria.parcela_id).where(
        TransacaoBancaria.organizacao_id == usuario.organizacao_id,
        TransacaoBancaria.status == "conciliada",
        TransacaoBancaria.parcela_id.is_not(None),
    )
    linhas = (
        await session.execute(
            select(
                ParcelaFinanceira.id,
                ParcelaFinanceira.numero,
                ParcelaFinanceira.valor_pago,
                ParcelaFinanceira.pago_em,
                LancamentoFinanceiro.descricao,
            )
            .join(LancamentoFinanceiro, LancamentoFinanceiro.id == ParcelaFinanceira.lancamento_id)
            .where(
                ParcelaFinanceira.organizacao_id == usuario.organizacao_id,
                LancamentoFinanceiro.organizacao_id == usuario.organizacao_id,
                LancamentoFinanceiro.tipo == tipo_lancamento_esperado(transacao.tipo),
                LancamentoFinanceiro.status != "cancelado",
                ParcelaFinanceira.status == "paga",
                ParcelaFinanceira.pago_em >= transacao.data - timedelta(days=JANELA_SUGESTAO_DIAS),
                ParcelaFinanceira.pago_em <= transacao.data + timedelta(days=JANELA_SUGESTAO_DIAS),
                ParcelaFinanceira.id.not_in(ja_conciliadas),
                # O filtro de valor vai na consulta (e não só em Python) para que o limite abaixo
                # nunca descarte uma parcela compatível em favor de uma de valor muito diferente.
                ParcelaFinanceira.valor_pago.between(
                    Decimal(transacao.valor) * (1 - TOLERANCIA_VALOR_SUGESTAO),
                    Decimal(transacao.valor) * (1 + TOLERANCIA_VALOR_SUGESTAO),
                ),
            )
            .order_by(func.abs(ParcelaFinanceira.valor_pago - transacao.valor), ParcelaFinanceira.id)
            .limit(200)
        )
    ).all()
    sugestoes = []
    for parcela_id, numero, valor_pago, pago_em, descricao in linhas:
        valor_pago = Decimal(valor_pago or 0)
        pontos = pontuar(transacao.valor, transacao.data, transacao.descricao, valor_pago, pago_em, descricao)
        if pontos is None:
            continue
        sugestoes.append(
            {
                "parcela_id": parcela_id,
                "descricao": descricao,
                "numero": numero,
                "valor_pago": valor_pago,
                "diferenca": valor_pago - Decimal(transacao.valor),
                "pago_em": pago_em,
                "pontuacao": pontos,
                "confianca": "alta" if pontos >= 90 else "media" if pontos >= 70 else "baixa",
            }
        )
    sugestoes.sort(key=lambda item: (-item["pontuacao"], abs(item["diferenca"]), item["parcela_id"]))
    sugestoes = sugestoes[:10]
    # Ambígua: mais de uma candidata com valor idêntico e pontuação alta -- a pessoa precisa escolher.
    exatas = [item for item in sugestoes if item["diferenca"] == 0 and item["pontuacao"] >= 90]
    return {"transacao_id": transacao.id, "ambigua": len(exatas) > 1, "sugestoes": sugestoes}
