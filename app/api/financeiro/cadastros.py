from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.financeiro.comum import (
    PREFIXO_FINANCEIRO,
    ManageDep,
    SessionDep,
    ViewDep,
    _auditar,
    _empresa_cliente,
    _forma_pagamento,
)
from app.api.financeiro.schemas import CategoriaCreate, EmpresaFinanceiraCreate, FormaPagamentoCreate
from app.auth import UsuarioAutenticado
from app.crm import normalizar_empresa
from app.models import (
    CategoriaFinanceira,
    ContaFinanceira,
    EmpresaCRM,
    FormaPagamentoFinanceira,
    PlanoContas,
    RetribuicaoInpi,
)

router = APIRouter(prefix=PREFIXO_FINANCEIRO, tags=["financeiro"])


@router.get("/referencias")
async def referencias(
    session: SessionDep,
    usuario: ViewDep,
    tipo: Literal["pagar", "receber"] = "receber",
) -> dict:
    categorias = (
        (
            await session.execute(
                select(CategoriaFinanceira)
                .where(
                    CategoriaFinanceira.organizacao_id == usuario.organizacao_id,
                    CategoriaFinanceira.ativo.is_(True),
                )
                .order_by(CategoriaFinanceira.nome)
            )
        )
        .scalars()
        .all()
    )
    formas = (
        (
            await session.execute(
                select(FormaPagamentoFinanceira)
                .where(
                    FormaPagamentoFinanceira.organizacao_id == usuario.organizacao_id,
                    FormaPagamentoFinanceira.ativo.is_(True),
                )
                .order_by(FormaPagamentoFinanceira.nome)
            )
        )
        .scalars()
        .all()
    )
    natureza_contabil = "receita" if tipo == "receber" else "despesa"
    contas_contabeis = (
        (
            await session.execute(
                select(PlanoContas)
                .where(
                    PlanoContas.organizacao_id == usuario.organizacao_id,
                    PlanoContas.natureza == natureza_contabil,
                    PlanoContas.ativo.is_(True),
                )
                .order_by(PlanoContas.codigo)
            )
        )
        .scalars()
        .all()
    )
    contas_financeiras = (
        (
            await session.execute(
                select(ContaFinanceira)
                .where(ContaFinanceira.organizacao_id == usuario.organizacao_id, ContaFinanceira.ativa.is_(True))
                .order_by(ContaFinanceira.nome)
            )
        )
        .scalars()
        .all()
    )
    return {
        "empresas": [],
        "contas_financeiras": [{"id": x.id, "nome": x.nome, "tipo": x.tipo} for x in contas_financeiras],
        "contas_contabeis": [
            {"id": x.id, "codigo": x.codigo, "nome": x.nome, "natureza": x.natureza} for x in contas_contabeis
        ],
        "categorias": [
            {"id": x.id, "nome": x.nome, "tipo": x.tipo, "categoria_pai_id": x.categoria_pai_id} for x in categorias
        ],
        "formas_pagamento": [
            {
                "id": x.id,
                "nome": x.nome,
                "tipo": x.tipo,
                "permite_parcelamento": x.permite_parcelamento,
                "maximo_parcelas": x.maximo_parcelas,
            }
            for x in formas
        ],
    }


@router.get("/empresas")
async def listar_empresas_financeiras(session: SessionDep, usuario: ViewDep) -> dict:
    empresas = (
        (
            await session.execute(
                select(EmpresaCRM)
                .where(EmpresaCRM.organizacao_id == usuario.organizacao_id)
                .order_by(EmpresaCRM.nome)
                .limit(500)
            )
        )
        .scalars()
        .all()
    )
    return {
        "empresas": [
            {
                "id": item.id,
                "nome": item.nome,
                "documento": item.documento,
                "email": item.email,
                "telefone": item.telefone,
            }
            for item in empresas
        ]
    }


@router.post("/empresas", status_code=201)
async def criar_empresa_financeira(dados: EmpresaFinanceiraCreate, session: SessionDep, usuario: ManageDep) -> dict:
    nome = dados.nome.strip()
    normalizado = normalizar_empresa(nome)
    existente = (
        await session.execute(
            select(EmpresaCRM).where(
                EmpresaCRM.organizacao_id == usuario.organizacao_id,
                EmpresaCRM.nome_normalizado == normalizado,
            )
        )
    ).scalar_one_or_none()
    if existente:
        return {"id": existente.id, "nome": existente.nome, "idempotente": True}
    empresa = EmpresaCRM(
        organizacao_id=usuario.organizacao_id,
        nome=nome,
        nome_normalizado=normalizado,
        documento=dados.documento,
        email=dados.email,
        telefone=dados.telefone,
        segmento=dados.segmento,
        observacoes=dados.observacoes,
    )
    session.add(empresa)
    await session.commit()
    return {"id": empresa.id, "nome": empresa.nome, "idempotente": False}


@router.get("/formas-pagamento")
async def listar_formas_pagamento(session: SessionDep, usuario: ViewDep) -> dict:
    formas = (
        (
            await session.execute(
                select(FormaPagamentoFinanceira)
                .where(FormaPagamentoFinanceira.organizacao_id == usuario.organizacao_id)
                .order_by(FormaPagamentoFinanceira.ativo.desc(), FormaPagamentoFinanceira.nome)
            )
        )
        .scalars()
        .all()
    )
    return {
        "itens": [
            {
                "id": x.id,
                "nome": x.nome,
                "tipo": x.tipo,
                "permite_parcelamento": x.permite_parcelamento,
                "maximo_parcelas": x.maximo_parcelas,
                "ativo": x.ativo,
                "criado_em": x.criado_em,
            }
            for x in formas
        ]
    }


async def _salvar_forma_pagamento(
    dados: FormaPagamentoCreate,
    request: Request,
    session: AsyncSession,
    usuario: UsuarioAutenticado,
    forma: FormaPagamentoFinanceira | None = None,
) -> FormaPagamentoFinanceira:
    nome = dados.nome.strip()
    duplicada = (
        await session.execute(
            select(FormaPagamentoFinanceira.id).where(
                FormaPagamentoFinanceira.organizacao_id == usuario.organizacao_id,
                func.lower(FormaPagamentoFinanceira.nome) == nome.lower(),
                *([FormaPagamentoFinanceira.id != forma.id] if forma else []),
            )
        )
    ).scalar_one_or_none()
    if duplicada:
        raise HTTPException(409, "Forma de pagamento já cadastrada")
    maximo = dados.maximo_parcelas if dados.permite_parcelamento else 1
    if forma is None:
        forma = FormaPagamentoFinanceira(organizacao_id=usuario.organizacao_id)
        session.add(forma)
    forma.nome = nome
    forma.tipo = dados.tipo
    forma.permite_parcelamento = dados.permite_parcelamento
    forma.maximo_parcelas = maximo
    forma.ativo = dados.ativo
    await session.flush()
    _auditar(
        session,
        request,
        usuario,
        "salvar_forma_pgto",
        f"forma-pagamento:{forma.id}",
        {"nome": nome, "tipo": dados.tipo, "maximo_parcelas": maximo, "ativo": dados.ativo},
    )
    await session.commit()
    return forma


@router.post("/formas-pagamento", status_code=201)
async def criar_forma_pagamento(
    dados: FormaPagamentoCreate, request: Request, session: SessionDep, usuario: ManageDep
) -> dict:
    forma = await _salvar_forma_pagamento(dados, request, session, usuario)
    return {"id": forma.id, "status": "criada"}


@router.put("/formas-pagamento/{forma_id}")
async def editar_forma_pagamento(
    forma_id: int,
    dados: FormaPagamentoCreate,
    request: Request,
    session: SessionDep,
    usuario: ManageDep,
) -> dict:
    forma = await _forma_pagamento(session, usuario, forma_id, exigir_ativa=False)
    await _salvar_forma_pagamento(dados, request, session, usuario, forma)
    return {"id": forma.id, "status": "atualizada"}


class RetribuicaoInput(BaseModel):
    descricao: str = Field(min_length=2, max_length=200)
    codigo: str | None = Field(default=None, max_length=10)
    valor_normal: Decimal | None = Field(default=None, ge=0)
    valor_reduzido: Decimal | None = Field(default=None, ge=0)
    fase_sugerida: str | None = Field(default=None, max_length=30)
    ativo: bool = True
    observacoes: str | None = Field(default=None, max_length=2000)


class RetribuicaoCreate(RetribuicaoInput):
    servico: str = Field(min_length=2, max_length=60)


def _retribuicao_dict(x: RetribuicaoInpi) -> dict:
    return {
        "id": x.id,
        "servico": x.servico,
        "descricao": x.descricao,
        "grupo": x.grupo,
        "codigo": x.codigo,
        "valor_normal": x.valor_normal,
        "valor_reduzido": x.valor_reduzido,
        "fase_sugerida": x.fase_sugerida,
        "confirmado": x.confirmado,
        "ativo": x.ativo,
        "observacoes": x.observacoes,
        "atualizado_em": x.atualizado_em,
    }


@router.get("/retribuicoes")
async def listar_retribuicoes(session: SessionDep, usuario: ViewDep) -> dict:
    itens = (
        (await session.execute(select(RetribuicaoInpi).order_by(RetribuicaoInpi.ordem, RetribuicaoInpi.descricao)))
        .scalars()
        .all()
    )
    return {
        "itens": [_retribuicao_dict(x) for x in itens],
        "pendentes": sum(1 for x in itens if not x.confirmado),
    }


@router.post("/retribuicoes", status_code=201)
async def criar_retribuicao(
    dados: RetribuicaoCreate, request: Request, session: SessionDep, usuario: ManageDep
) -> dict:
    servico = dados.servico.strip()
    duplicada = (
        await session.execute(select(RetribuicaoInpi.id).where(func.lower(RetribuicaoInpi.servico) == servico.lower()))
    ).scalar_one_or_none()
    if duplicada:
        raise HTTPException(409, "Serviço já cadastrado")
    ordem = (await session.execute(select(func.coalesce(func.max(RetribuicaoInpi.ordem), 0)))).scalar_one() + 1
    item = RetribuicaoInpi(
        servico=servico,
        descricao=dados.descricao.strip(),
        codigo=(dados.codigo or None),
        valor_normal=dados.valor_normal,
        valor_reduzido=dados.valor_reduzido,
        fase_sugerida=(dados.fase_sugerida or None),
        ativo=dados.ativo,
        observacoes=dados.observacoes,
        confirmado=True,
        ordem=ordem,
    )
    session.add(item)
    await session.flush()
    _auditar(
        session,
        request,
        usuario,
        "criar_retribuicao",
        f"retribuicao:{item.id}",
        {"servico": servico},
    )
    await session.commit()
    return {"id": item.id, "status": "criada"}


@router.put("/retribuicoes/{item_id}")
async def editar_retribuicao(
    item_id: int, dados: RetribuicaoInput, request: Request, session: SessionDep, usuario: ManageDep
) -> dict:
    item = (await session.execute(select(RetribuicaoInpi).where(RetribuicaoInpi.id == item_id))).scalar_one_or_none()
    if item is None:
        raise HTTPException(404, "Retribuição não encontrada")
    item.descricao = dados.descricao.strip()
    item.codigo = dados.codigo or None
    item.valor_normal = dados.valor_normal
    item.valor_reduzido = dados.valor_reduzido
    item.fase_sugerida = dados.fase_sugerida or None
    item.ativo = dados.ativo
    item.observacoes = dados.observacoes
    item.confirmado = True
    _auditar(
        session,
        request,
        usuario,
        "editar_retribuicao",
        f"retribuicao:{item.id}",
        {"valor_normal": str(dados.valor_normal), "valor_reduzido": str(dados.valor_reduzido)},
    )
    await session.commit()
    return {"id": item.id, "status": "atualizada"}


@router.get("/categorias")
async def listar_categorias(session: SessionDep, usuario: ViewDep) -> dict:
    categorias = (
        (
            await session.execute(
                select(CategoriaFinanceira)
                .where(CategoriaFinanceira.organizacao_id == usuario.organizacao_id)
                .order_by(CategoriaFinanceira.ativo.desc(), CategoriaFinanceira.nome)
            )
        )
        .scalars()
        .all()
    )
    return {
        "itens": [
            {
                "id": x.id,
                "nome": x.nome,
                "tipo": x.tipo,
                "categoria_pai_id": x.categoria_pai_id,
                "ativo": x.ativo,
                "criado_em": x.criado_em,
            }
            for x in categorias
        ]
    }


async def _categoria_pai(
    session: AsyncSession, usuario: UsuarioAutenticado, categoria_pai_id: int | None
) -> CategoriaFinanceira | None:
    if not categoria_pai_id:
        return None
    pai = (
        await session.execute(
            select(CategoriaFinanceira).where(
                CategoriaFinanceira.id == categoria_pai_id,
                CategoriaFinanceira.organizacao_id == usuario.organizacao_id,
            )
        )
    ).scalar_one_or_none()
    if pai is None:
        raise HTTPException(404, "Categoria pai não encontrada")
    # Pedido do usuário (22/09/2026): profundidade limitada a 1 nível --
    # uma subcategoria não pode, por sua vez, ter subcategorias.
    if pai.categoria_pai_id is not None:
        raise HTTPException(422, "Não é possível criar uma subcategoria de outra subcategoria")
    return pai


async def _salvar_categoria(
    dados: CategoriaCreate,
    request: Request,
    session: AsyncSession,
    usuario: UsuarioAutenticado,
    categoria: CategoriaFinanceira | None = None,
) -> CategoriaFinanceira:
    nome = dados.nome.strip()
    pai = await _categoria_pai(session, usuario, dados.categoria_pai_id)
    if pai is not None and categoria is not None and pai.id == categoria.id:
        raise HTTPException(422, "Uma categoria não pode ser subcategoria de si mesma")
    if pai is not None and categoria is not None:
        tem_filhas = (
            await session.execute(select(exists().where(CategoriaFinanceira.categoria_pai_id == categoria.id)))
        ).scalar_one()
        if tem_filhas:
            raise HTTPException(422, "Esta categoria já tem subcategorias -- não pode virar subcategoria de outra")
    # Subcategoria sempre herda o tipo do pai, pra não ficar incoerente com
    # ele em telas que filtram categoria por tipo (pagar/receber).
    tipo = pai.tipo if pai else dados.tipo
    duplicada = (
        await session.execute(
            select(CategoriaFinanceira.id).where(
                CategoriaFinanceira.organizacao_id == usuario.organizacao_id,
                func.lower(CategoriaFinanceira.nome) == nome.lower(),
                CategoriaFinanceira.tipo == tipo,
                *([CategoriaFinanceira.id != categoria.id] if categoria else []),
            )
        )
    ).scalar_one_or_none()
    if duplicada:
        raise HTTPException(409, "Categoria já cadastrada")
    if categoria is not None and not dados.ativo:
        tem_filhas_ativas = (
            await session.execute(
                select(
                    exists().where(
                        CategoriaFinanceira.categoria_pai_id == categoria.id,
                        CategoriaFinanceira.ativo.is_(True),
                    )
                )
            )
        ).scalar_one()
        if tem_filhas_ativas:
            raise HTTPException(409, "Desative as subcategorias antes de desativar esta categoria")
    if categoria is None:
        categoria = CategoriaFinanceira(organizacao_id=usuario.organizacao_id)
        session.add(categoria)
    categoria.nome = nome
    categoria.tipo = tipo
    categoria.categoria_pai_id = pai.id if pai else None
    categoria.ativo = dados.ativo
    await session.flush()
    _auditar(
        session,
        request,
        usuario,
        "salvar_categoria",
        f"categoria-financeira:{categoria.id}",
        {"nome": nome, "tipo": tipo, "categoria_pai_id": categoria.categoria_pai_id, "ativo": dados.ativo},
    )
    await session.commit()
    return categoria


@router.post("/categorias", status_code=201)
async def criar_categoria(dados: CategoriaCreate, request: Request, session: SessionDep, usuario: ManageDep) -> dict:
    categoria = await _salvar_categoria(dados, request, session, usuario)
    return {
        "id": categoria.id,
        "nome": categoria.nome,
        "tipo": categoria.tipo,
        "categoria_pai_id": categoria.categoria_pai_id,
    }


@router.put("/categorias/{categoria_id}")
async def editar_categoria(
    categoria_id: int, dados: CategoriaCreate, request: Request, session: SessionDep, usuario: ManageDep
) -> dict:
    categoria = (
        await session.execute(
            select(CategoriaFinanceira).where(
                CategoriaFinanceira.id == categoria_id,
                CategoriaFinanceira.organizacao_id == usuario.organizacao_id,
            )
        )
    ).scalar_one_or_none()
    if categoria is None:
        raise HTTPException(404, "Categoria não encontrada")
    await _salvar_categoria(dados, request, session, usuario, categoria)
    return {"id": categoria.id, "status": "atualizada"}


@router.get("/empresas/pesquisar")
async def pesquisar_empresas_financeiras(
    session: SessionDep,
    usuario: ViewDep,
    busca: Annotated[str, Query(min_length=1, max_length=120)],
    tipo: Literal["pagar", "receber"] = "receber",
    deslocamento: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> dict:
    """Busca sob demanda; '/' solicita a lista completa paginada em vez de
    carregar centenas de opções em todos os formulários por padrão."""
    filtros = [EmpresaCRM.organizacao_id == usuario.organizacao_id]
    if tipo == "receber":
        filtros.append(_empresa_cliente(usuario))
    termo = busca.strip()
    if termo != "/":
        if len(termo) < 2:
            raise HTTPException(422, "Informe ao menos 2 caracteres ou '/' para listar empresas")
        filtros.append(EmpresaCRM.nome.ilike(f"%{termo}%"))
    total = (await session.execute(select(func.count()).select_from(EmpresaCRM).where(*filtros))).scalar_one()
    empresas = (
        (
            await session.execute(
                select(EmpresaCRM).where(*filtros).order_by(EmpresaCRM.nome).offset(deslocamento).limit(100)
            )
        )
        .scalars()
        .all()
    )
    return {
        "itens": [{"id": item.id, "nome": item.nome} for item in empresas],
        "total": total,
        "deslocamento": deslocamento,
        "tem_mais": deslocamento + len(empresas) < total,
    }
