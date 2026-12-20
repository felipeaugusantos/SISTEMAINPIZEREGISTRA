"""Chamados de suporte (tickets): o cliente abre pelo portal, a equipe atende
pelo painel. Inspirado no módulo de tickets do Perfex CRM, adaptado ao modelo
multi-escritório (RLS por organização), ao portal do cliente e ao SLA por
prioridade. Notas internas nunca são devolvidas ao portal."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.portal_cliente import (
    ClientCsrfDep,
    ClientDep,
    _auditar_cliente,
    _auditar_operador,
)
from app.auth import UsuarioAutenticado, exigir_permissao
from app.database import get_session
from app.models import ChamadoSuporte, ClientePortal, Lead, Processo, RespostaChamadoSuporte, UsuarioOperacoes
from app.ratelimit import RateLimiter

router = APIRouter(tags=["suporte"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]
ViewDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("leads.view"))]
ManageDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("leads.manage"))]

CATEGORIAS = ("duvida", "processo", "documento", "financeiro", "tecnico", "outro")
PRIORIDADES = ("baixa", "normal", "alta", "urgente")
STATUS_ABERTOS = ("aberto", "em_andamento", "aguardando_cliente")
STATUS_VALIDOS = (*STATUS_ABERTOS, "resolvido", "fechado")
STATUS_ENCERRADOS = ("resolvido", "fechado")
# Prazo para a primeira resposta da equipe, em horas, por prioridade.
SLA_HORAS = {"urgente": 4, "alta": 8, "normal": 24, "baixa": 72}

Categoria = Literal["duvida", "processo", "documento", "financeiro", "tecnico", "outro"]
Prioridade = Literal["baixa", "normal", "alta", "urgente"]
StatusChamado = Literal["aberto", "em_andamento", "aguardando_cliente", "resolvido", "fechado"]

_limitar_abertura = RateLimiter(limite=10, janela_segundos=3600, escopo="portal-chamado")
_limitar_resposta = RateLimiter(limite=30, janela_segundos=60, escopo="portal-chamado-resposta")


class ChamadoPortalInput(BaseModel):
    assunto: str = Field(min_length=3, max_length=200)
    mensagem: str = Field(min_length=3, max_length=4000)
    categoria: Categoria = "duvida"


class ChamadoAdminInput(BaseModel):
    lead_id: int = Field(ge=1)
    assunto: str = Field(min_length=3, max_length=200)
    mensagem: str = Field(min_length=3, max_length=4000)
    categoria: Categoria = "duvida"
    prioridade: Prioridade = "normal"
    processo_id: int | None = Field(default=None, ge=1)
    responsavel_id: int | None = Field(default=None, ge=1)


class RespostaInput(BaseModel):
    mensagem: str = Field(min_length=1, max_length=4000)


class RespostaAdminInput(RespostaInput):
    interna: bool = False


class ChamadoUpdate(BaseModel):
    status: StatusChamado | None = None
    prioridade: Prioridade | None = None
    categoria: Categoria | None = None
    responsavel_id: int | None = Field(default=None, ge=1)
    remover_responsavel: bool = False


def agora() -> datetime:
    return datetime.now(UTC)


def calcular_prazo(prioridade: str, base: datetime | None = None) -> datetime:
    return (base or agora()) + timedelta(hours=SLA_HORAS.get(prioridade, SLA_HORAS["normal"]))


def numero_chamado(sequencia: int) -> str:
    return f"CH-{sequencia:06d}"


def chamado_vencido(chamado: ChamadoSuporte, referencia: datetime | None = None) -> bool:
    """SLA estourado: ainda sem primeira resposta da equipe depois do prazo."""
    if chamado.status in STATUS_ENCERRADOS or chamado.primeira_resposta_em is not None:
        return False
    if chamado.prazo_resposta_em is None:
        return False
    return chamado.prazo_resposta_em < (referencia or agora())


def _serializar(chamado: ChamadoSuporte, *, admin: bool, extras: dict | None = None) -> dict:
    dados = {
        "id": chamado.id,
        "numero": numero_chamado(chamado.sequencia),
        "assunto": chamado.assunto,
        "categoria": chamado.categoria,
        "prioridade": chamado.prioridade,
        "status": chamado.status,
        "processo_id": chamado.processo_id,
        "criado_em": chamado.criado_em,
        "atualizado_em": chamado.atualizado_em,
        "resolvido_em": chamado.resolvido_em,
    }
    if admin:
        dados.update(
            {
                "lead_id": chamado.lead_id,
                "cliente_id": chamado.cliente_id,
                "responsavel_id": chamado.responsavel_id,
                "origem": chamado.origem,
                "prazo_resposta_em": chamado.prazo_resposta_em,
                "primeira_resposta_em": chamado.primeira_resposta_em,
                "sla_vencido": chamado_vencido(chamado),
            }
        )
    if extras:
        dados.update(extras)
    return dados


def _serializar_resposta(resposta: RespostaChamadoSuporte, *, admin: bool) -> dict:
    dados = {
        "id": resposta.id,
        "autor_tipo": resposta.autor_tipo,
        "mensagem": resposta.mensagem,
        "criado_em": resposta.criado_em,
    }
    if admin:
        dados["interna"] = resposta.interna
        dados["autor_id"] = resposta.autor_id
    return dados


async def _criar_chamado(
    session: AsyncSession,
    *,
    organizacao_id: int,
    lead_id: int,
    cliente_id: int | None,
    assunto: str,
    mensagem: str,
    categoria: str,
    prioridade: str,
    origem: str,
    autor_tipo: str,
    autor_id: int | None,
    processo_id: int | None = None,
    responsavel_id: int | None = None,
) -> ChamadoSuporte:
    """Cria chamado + mensagem inicial com número sequencial por organização.
    Colisão concorrente na sequência é resolvida repetindo com a próxima."""
    ultimo_erro: IntegrityError | None = None
    for _ in range(3):
        maxima = (
            await session.execute(
                select(func.coalesce(func.max(ChamadoSuporte.sequencia), 0)).where(
                    ChamadoSuporte.organizacao_id == organizacao_id
                )
            )
        ).scalar_one()
        chamado = ChamadoSuporte(
            organizacao_id=organizacao_id,
            sequencia=int(maxima) + 1,
            lead_id=lead_id,
            cliente_id=cliente_id,
            processo_id=processo_id,
            responsavel_id=responsavel_id,
            assunto=assunto.strip(),
            categoria=categoria,
            prioridade=prioridade,
            status="aberto",
            origem=origem,
            prazo_resposta_em=calcular_prazo(prioridade),
        )
        try:
            async with session.begin_nested():
                session.add(chamado)
                await session.flush()
        except IntegrityError as exc:
            ultimo_erro = exc
            continue
        session.add(
            RespostaChamadoSuporte(
                organizacao_id=organizacao_id,
                chamado_id=chamado.id,
                autor_tipo=autor_tipo,
                autor_id=autor_id,
                mensagem=mensagem.strip(),
            )
        )
        return chamado
    raise HTTPException(status.HTTP_409_CONFLICT, "Não foi possível numerar o chamado, tente novamente") from ultimo_erro


async def _chamado_da_org(session: AsyncSession, chamado_id: int, organizacao_id: int) -> ChamadoSuporte:
    chamado = (
        await session.execute(
            select(ChamadoSuporte).where(
                ChamadoSuporte.id == chamado_id, ChamadoSuporte.organizacao_id == organizacao_id
            )
        )
    ).scalar_one_or_none()
    if chamado is None:
        raise HTTPException(404, "Chamado não encontrado")
    return chamado


async def _respostas(session: AsyncSession, chamado_id: int, *, admin: bool) -> list[RespostaChamadoSuporte]:
    consulta = select(RespostaChamadoSuporte).where(RespostaChamadoSuporte.chamado_id == chamado_id)
    if not admin:
        consulta = consulta.where(RespostaChamadoSuporte.interna.is_(False))
    return list((await session.execute(consulta.order_by(RespostaChamadoSuporte.criado_em, RespostaChamadoSuporte.id))).scalars().all())


# ---------------------------------------------------------------- portal ----


@router.get("/v1/portal/chamados")
async def listar_chamados_portal(cliente: ClientDep, session: SessionDep) -> dict:
    itens = (
        (
            await session.execute(
                select(ChamadoSuporte)
                .where(ChamadoSuporte.lead_id == cliente.lead_id, ChamadoSuporte.organizacao_id == cliente.organizacao_id)
                .order_by(ChamadoSuporte.atualizado_em.desc())
            )
        )
        .scalars()
        .all()
    )
    return {"chamados": [_serializar(c, admin=False) for c in itens], "categorias": list(CATEGORIAS)}


@router.post("/v1/portal/chamados", status_code=status.HTTP_201_CREATED)
async def abrir_chamado_portal(
    dados: ChamadoPortalInput, request: Request, cliente: ClientCsrfDep, session: SessionDep
) -> dict:
    _limitar_abertura.aplicar(f"cliente:{cliente.id}")
    lead = (
        await session.execute(
            select(Lead).where(Lead.id == cliente.lead_id, Lead.organizacao_id == cliente.organizacao_id)
        )
    ).scalar_one_or_none()
    chamado = await _criar_chamado(
        session,
        organizacao_id=cliente.organizacao_id,
        lead_id=cliente.lead_id,
        cliente_id=cliente.id,
        assunto=dados.assunto,
        mensagem=dados.mensagem,
        categoria=dados.categoria,
        prioridade="normal",
        origem="portal",
        autor_tipo="cliente",
        autor_id=cliente.id,
        processo_id=cliente.processo_id,
        responsavel_id=lead.responsavel_id if lead is not None else None,
    )
    _auditar_cliente(session, cliente, request, "abrir_chamado", f"chamado:{chamado.id}")
    await session.commit()
    return _serializar(chamado, admin=False)


async def _chamado_do_cliente(session: AsyncSession, chamado_id: int, cliente: ClientePortal) -> ChamadoSuporte:
    chamado = await _chamado_da_org(session, chamado_id, cliente.organizacao_id)
    if chamado.lead_id != cliente.lead_id:
        raise HTTPException(404, "Chamado não encontrado")
    return chamado


@router.get("/v1/portal/chamados/{chamado_id}")
async def detalhar_chamado_portal(chamado_id: int, cliente: ClientDep, session: SessionDep) -> dict:
    chamado = await _chamado_do_cliente(session, chamado_id, cliente)
    respostas = await _respostas(session, chamado.id, admin=False)
    return _serializar(chamado, admin=False, extras={"respostas": [_serializar_resposta(r, admin=False) for r in respostas]})


@router.post("/v1/portal/chamados/{chamado_id}/respostas", status_code=status.HTTP_201_CREATED)
async def responder_chamado_portal(
    chamado_id: int, dados: RespostaInput, request: Request, cliente: ClientCsrfDep, session: SessionDep
) -> dict:
    _limitar_resposta.aplicar(f"cliente:{cliente.id}")
    chamado = await _chamado_do_cliente(session, chamado_id, cliente)
    if chamado.status == "fechado":
        raise HTTPException(409, "Este chamado está fechado. Abra um novo chamado.")
    resposta = RespostaChamadoSuporte(
        organizacao_id=cliente.organizacao_id,
        chamado_id=chamado.id,
        autor_tipo="cliente",
        autor_id=cliente.id,
        mensagem=dados.mensagem.strip(),
    )
    session.add(resposta)
    # Resposta do cliente reabre o chamado e devolve a bola para a equipe.
    if chamado.status in ("aguardando_cliente", "resolvido"):
        chamado.status = "aberto"
        chamado.resolvido_em = None
    chamado.atualizado_em = agora()
    _auditar_cliente(session, cliente, request, "responder_chamado", f"chamado:{chamado.id}")
    await session.commit()
    return {"id": resposta.id, "status": chamado.status}


# ----------------------------------------------------------------- admin ----


@router.get("/v1/admin/chamados")
async def listar_chamados_admin(
    session: SessionDep,
    usuario: ViewDep,
    status_filtro: Annotated[str | None, Query(alias="status")] = None,
    prioridade: Annotated[str | None, Query()] = None,
    responsavel_id: Annotated[int | None, Query(ge=1)] = None,
    lead_id: Annotated[int | None, Query(ge=1)] = None,
    vencidos: Annotated[bool, Query()] = False,
    busca: Annotated[str | None, Query(max_length=100)] = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 100,
) -> dict:
    filtros = [ChamadoSuporte.organizacao_id == usuario.organizacao_id]
    if status_filtro == "abertos":
        filtros.append(ChamadoSuporte.status.in_(STATUS_ABERTOS))
    elif status_filtro in STATUS_VALIDOS:
        filtros.append(ChamadoSuporte.status == status_filtro)
    elif status_filtro:
        raise HTTPException(422, "Status inválido")
    if prioridade:
        if prioridade not in PRIORIDADES:
            raise HTTPException(422, "Prioridade inválida")
        filtros.append(ChamadoSuporte.prioridade == prioridade)
    if responsavel_id:
        filtros.append(ChamadoSuporte.responsavel_id == responsavel_id)
    if lead_id:
        filtros.append(ChamadoSuporte.lead_id == lead_id)
    if vencidos:
        filtros.extend(
            [
                ChamadoSuporte.status.in_(STATUS_ABERTOS),
                ChamadoSuporte.primeira_resposta_em.is_(None),
                ChamadoSuporte.prazo_resposta_em < agora(),
            ]
        )
    if busca:
        termo = f"%{busca.strip()}%"
        condicoes = [ChamadoSuporte.assunto.ilike(termo)]
        digitos = "".join(ch for ch in busca if ch.isdigit())
        if digitos and (busca.strip().upper().startswith("CH") or busca.strip().isdigit()):
            condicoes.append(ChamadoSuporte.sequencia == int(digitos))
        filtros.append(or_(*condicoes))
    itens = (
        (
            await session.execute(
                select(ChamadoSuporte).where(*filtros).order_by(ChamadoSuporte.atualizado_em.desc()).limit(limite)
            )
        )
        .scalars()
        .all()
    )
    return {"chamados": [_serializar(c, admin=True) for c in itens]}


@router.get("/v1/admin/chamados/indicadores")
async def indicadores_chamados(session: SessionDep, usuario: ViewDep) -> dict:
    org = ChamadoSuporte.organizacao_id == usuario.organizacao_id
    por_status = dict(
        (
            await session.execute(
                select(ChamadoSuporte.status, func.count()).where(org).group_by(ChamadoSuporte.status)
            )
        ).all()
    )
    vencidos = (
        await session.execute(
            select(func.count()).where(
                org,
                ChamadoSuporte.status.in_(STATUS_ABERTOS),
                ChamadoSuporte.primeira_resposta_em.is_(None),
                ChamadoSuporte.prazo_resposta_em < agora(),
            )
        )
    ).scalar_one()
    sem_responsavel = (
        await session.execute(
            select(func.count()).where(org, ChamadoSuporte.status.in_(STATUS_ABERTOS), ChamadoSuporte.responsavel_id.is_(None))
        )
    ).scalar_one()
    return {
        "por_status": {s: int(por_status.get(s, 0)) for s in STATUS_VALIDOS},
        "abertos": sum(int(por_status.get(s, 0)) for s in STATUS_ABERTOS),
        "sla_vencidos": int(vencidos),
        "sem_responsavel": int(sem_responsavel),
    }


@router.post("/v1/admin/chamados", status_code=status.HTTP_201_CREATED)
async def abrir_chamado_admin(dados: ChamadoAdminInput, request: Request, session: SessionDep, usuario: ManageDep) -> dict:
    lead = (
        await session.execute(
            select(Lead).where(Lead.id == dados.lead_id, Lead.organizacao_id == usuario.organizacao_id)
        )
    ).scalar_one_or_none()
    if lead is None:
        raise HTTPException(404, "Lead não encontrado")
    if dados.processo_id is not None:
        existe = (
            await session.execute(
                select(Processo.id).where(Processo.id == dados.processo_id, Processo.organizacao_id == usuario.organizacao_id)
            )
        ).scalar_one_or_none()
        if existe is None:
            raise HTTPException(404, "Processo não encontrado")
    await _validar_responsavel(session, usuario, dados.responsavel_id)
    cliente = (
        await session.execute(
            select(ClientePortal).where(
                ClientePortal.lead_id == lead.id, ClientePortal.organizacao_id == usuario.organizacao_id
            )
        )
    ).scalar_one_or_none()
    chamado = await _criar_chamado(
        session,
        organizacao_id=usuario.organizacao_id,
        lead_id=lead.id,
        cliente_id=cliente.id if cliente else None,
        assunto=dados.assunto,
        mensagem=dados.mensagem,
        categoria=dados.categoria,
        prioridade=dados.prioridade,
        origem="admin",
        autor_tipo="operador",
        autor_id=usuario.id,
        processo_id=dados.processo_id,
        responsavel_id=dados.responsavel_id if dados.responsavel_id is not None else (lead.responsavel_id or usuario.id),
    )
    # Aberto pela equipe: a mensagem inicial já conta como primeiro atendimento.
    chamado.primeira_resposta_em = agora()
    # Explícito: sem isso o onupdate=func.now() expira o atributo no UPDATE e a
    # serialização dispara lazy load fora do greenlet (MissingGreenlet).
    chamado.atualizado_em = agora()
    _auditar_operador(session, usuario, request, "abrir_chamado", f"chamado:{chamado.id}")
    await session.commit()
    return _serializar(chamado, admin=True)


async def _validar_responsavel(session: AsyncSession, usuario: UsuarioAutenticado, responsavel_id: int | None) -> None:
    if responsavel_id is None:
        return
    existe = (
        await session.execute(
            select(UsuarioOperacoes.id).where(
                UsuarioOperacoes.id == responsavel_id,
                UsuarioOperacoes.organizacao_id == usuario.organizacao_id,
                UsuarioOperacoes.ativo.is_(True),
            )
        )
    ).scalar_one_or_none()
    if existe is None:
        raise HTTPException(404, "Responsável não encontrado")


@router.get("/v1/admin/chamados/{chamado_id}")
async def detalhar_chamado_admin(chamado_id: int, session: SessionDep, usuario: ViewDep) -> dict:
    chamado = await _chamado_da_org(session, chamado_id, usuario.organizacao_id)
    lead = (await session.execute(select(Lead).where(Lead.id == chamado.lead_id))).scalar_one_or_none()
    respostas = await _respostas(session, chamado.id, admin=True)
    return _serializar(
        chamado,
        admin=True,
        extras={
            "cliente_nome": getattr(lead, "nome", None),
            "respostas": [_serializar_resposta(r, admin=True) for r in respostas],
        },
    )


@router.post("/v1/admin/chamados/{chamado_id}/respostas", status_code=status.HTTP_201_CREATED)
async def responder_chamado_admin(
    chamado_id: int, dados: RespostaAdminInput, request: Request, session: SessionDep, usuario: ManageDep
) -> dict:
    chamado = await _chamado_da_org(session, chamado_id, usuario.organizacao_id)
    if chamado.status == "fechado":
        raise HTTPException(409, "Chamado fechado: reabra antes de responder")
    resposta = RespostaChamadoSuporte(
        organizacao_id=usuario.organizacao_id,
        chamado_id=chamado.id,
        autor_tipo="operador",
        autor_id=usuario.id,
        mensagem=dados.mensagem.strip(),
        interna=dados.interna,
    )
    session.add(resposta)
    if not dados.interna:
        if chamado.primeira_resposta_em is None:
            chamado.primeira_resposta_em = agora()
        # Resposta ao cliente passa a bola para ele, salvo se já resolvido.
        if chamado.status in ("aberto", "em_andamento"):
            chamado.status = "aguardando_cliente"
    if chamado.responsavel_id is None:
        chamado.responsavel_id = usuario.id
    chamado.atualizado_em = agora()
    _auditar_operador(session, usuario, request, "responder_chamado", f"chamado:{chamado.id}", {"interna": dados.interna})
    await session.commit()
    return {"id": resposta.id, "status": chamado.status}


@router.patch("/v1/admin/chamados/{chamado_id}")
async def atualizar_chamado_admin(
    chamado_id: int, dados: ChamadoUpdate, request: Request, session: SessionDep, usuario: ManageDep
) -> dict:
    chamado = await _chamado_da_org(session, chamado_id, usuario.organizacao_id)
    alteracoes: dict = {}
    if dados.responsavel_id is not None:
        await _validar_responsavel(session, usuario, dados.responsavel_id)
        chamado.responsavel_id = dados.responsavel_id
        alteracoes["responsavel_id"] = dados.responsavel_id
    elif dados.remover_responsavel:
        chamado.responsavel_id = None
        alteracoes["responsavel_id"] = None
    if dados.categoria is not None:
        chamado.categoria = dados.categoria
        alteracoes["categoria"] = dados.categoria
    if dados.prioridade is not None and dados.prioridade != chamado.prioridade:
        chamado.prioridade = dados.prioridade
        # Reprioriza o SLA a partir da abertura enquanto não houve resposta.
        if chamado.primeira_resposta_em is None:
            chamado.prazo_resposta_em = calcular_prazo(dados.prioridade, chamado.criado_em)
        alteracoes["prioridade"] = dados.prioridade
    if dados.status is not None and dados.status != chamado.status:
        chamado.status = dados.status
        chamado.resolvido_em = agora() if dados.status in STATUS_ENCERRADOS else None
        alteracoes["status"] = dados.status
    if not alteracoes:
        raise HTTPException(422, "Nenhuma alteração informada")
    chamado.atualizado_em = agora()
    _auditar_operador(session, usuario, request, "atualizar_chamado", f"chamado:{chamado.id}", alteracoes)
    await session.commit()
    return _serializar(chamado, admin=True)
