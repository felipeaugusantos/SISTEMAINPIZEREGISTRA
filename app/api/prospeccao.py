"""Radar de Prospecção -- Fase 1 (estrutura de Prospect).

docs/arquitetura-radar-prospeccao-2026-09-03.md: só CRUD, importação manual
e conversão em Lead. Coleta automática (Fase 2), enriquecimento (Fase 3),
triagem de marca (Fase 4) e score (Fase 5) entram depois, cada um com sua
própria migração -- esta fase não antecipa colunas que nenhum código ainda
preenche.
"""

import csv
import io
import re
from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.email_leads_config import substituir_placeholders_organizacao
from app.api.juridico import FUSO_BRASIL
from app.api.leads import _garantir_proxima_acao_padrao
from app.api.pesquisas import detectar_pesquisa_duplicada
from app.api.saas import SuperAdminDep
from app.auth import UsuarioAutenticado, exigir_permissao, hash_ip
from app.cnae import descricao_cnae
from app.crm import registrar_consentimento_prospeccao_comercial
from app.database import get_session
from app.emailing import enviar_email_prospeccao_lead, erro_cota_diaria_email
from app.ia_sombra import enfileirar_qualificacao_ia_se_ativa
from app.importacao_planilha import TAMANHO_MAXIMO_IMPORTACAO, ler_planilha, valor_coluna
from app.malware_scan import escanear_upload_ou_rejeitar
from app.marca import marca_organizacao
from app.mensageria import normalizar_telefone, verificar_permissao_envio
from app.models import (
    CampanhaProspeccao,
    EmpresaCRM,
    EventoAuditoria,
    HistoricoStatusProspect,
    ImportacaoCnpjRfb,
    Lead,
    Organizacao,
    PesquisaMarca,
    PoliticaProspeccao,
    Prospect,
    ProspectEnriquecimento,
    ProspectFonte,
    ProspectTriagem,
    StatusLead,
    StatusProspect,
    SupressaoProspeccao,
)
from app.prospeccao_cache_rfb import importacao_abandonada as _importacao_abandonada
from app.prospeccao_triagem import DISCLAIMER_TRIAGEM, extrair_marca_candidata
from app.proxy import cliente_ip
from app.queueing import enfileirar
from app.ratelimit import RateLimiter
from app.schemas import (
    CampanhaProspeccaoCreate,
    CampanhaProspeccaoListResponse,
    CampanhaProspeccaoResponse,
    DuplicatasProspectResponse,
    GrupoDuplicataProspect,
    ImportacaoCnpjRfbResponse,
    ImportacaoCnpjRfbTrigger,
    MesclarProspectRequest,
    PoliticaProspeccaoResponse,
    PoliticaProspeccaoUpdate,
    PrimeiroContatoRequest,
    ProspectCreate,
    ProspectListResponse,
    ProspectResponse,
    ProspectStatusUpdate,
    SupressaoProspeccaoCreate,
    SupressaoProspeccaoListResponse,
    SupressaoProspeccaoResponse,
)
from app.settings import get_settings

router = APIRouter(prefix="/v1/admin/prospects", tags=["prospeccao"])
router_campanhas = APIRouter(prefix="/v1/admin/prospeccao", tags=["prospeccao"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]
ProspeccaoViewDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("prospeccao.view"))]
ProspeccaoManageDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("prospeccao.manage"))]
ProspeccaoConvertDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("prospeccao.convert"))]
ProspeccaoExportDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("prospeccao.export"))]

# Limites separados por custo da operação. A chave inclui organização e
# usuário, evitando que uma organização consuma a capacidade das demais.
# Em produção o RateLimiter compartilha a janela entre instâncias via Redis.
_limitar_cadastro_manual = RateLimiter(limite=30, janela_segundos=60, escopo="radar-cadastro-manual")
_limitar_importacao = RateLimiter(limite=5, janela_segundos=300, escopo="radar-importacao")
_limitar_campanhas = RateLimiter(limite=10, janela_segundos=300, escopo="radar-campanhas")
# Primeiro contato é um a um: o teto impede usar a rota como disparo em massa.
_limitar_primeiro_contato = RateLimiter(limite=20, janela_segundos=600, escopo="radar-primeiro-contato")


def _aplicar_limite_radar(limitador: RateLimiter, usuario: UsuarioAutenticado) -> None:
    limitador.aplicar(f"organizacao:{usuario.organizacao_id}:usuario:{usuario.id}")

MOTIVOS_DESCARTE_PROSPECT: tuple[str, ...] = (
    "ja_e_cliente",
    "fora_do_perfil",
    "sem_contato_valido",
    "cnae_incompativel",
    "outro",
    "opt_out_lgpd",
    # Achado de 05/09/2026: triagem de marca com classificação "ja_e_titular"
    # (app/prospeccao_triagem.py) habilita descarte direto na tela.
    "ja_possui_marca_registrada",
)


def _auditar(
    session: AsyncSession,
    request: Request,
    usuario: UsuarioAutenticado,
    acao: str,
    recurso: str,
    detalhes: dict,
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


def _prospect_response(prospect: Prospect) -> ProspectResponse:
    dados = ProspectResponse.model_validate(prospect)
    dados.responsavel_nome = getattr(getattr(prospect, "responsavel", None), "nome", None)
    dados.cnae_principal_descricao = descricao_cnae(prospect.cnae_principal)
    return dados


def _digitos(valor: str | None) -> str:
    return "".join(c for c in (valor or "") if c.isdigit())


def _valor_csv(valor: object) -> str:
    """Evita que planilhas executem valores exportados como fórmulas."""
    texto = "" if valor is None else str(valor)
    if texto.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + texto
    return texto


def _filtros_prospects(
    usuario: UsuarioAutenticado,
    busca: str | None,
    status_prospect: str | None,
    uf: list[str] | None,
    cidade: list[str] | None,
    cnae_principal: str | None,
    responsavel_id: int | None,
    campanha_id: int | None,
) -> list:
    filtros = [Prospect.organizacao_id == usuario.organizacao_id]
    if busca:
        termo = f"%{busca.strip()}%"
        condicoes_busca = [
            Prospect.razao_social.ilike(termo),
            Prospect.nome_fantasia.ilike(termo),
            Prospect.cnpj.ilike(termo),
        ]
        digitos_busca = re.sub(r"\D", "", busca)
        if digitos_busca and digitos_busca != busca.strip():
            condicoes_busca.append(Prospect.cnpj.ilike(f"%{digitos_busca}%"))
        filtros.append(or_(*condicoes_busca))
    if status_prospect:
        filtros.append(Prospect.status == status_prospect)
    ufs = [item.strip().upper() for item in uf if item.strip()] if uf else []
    if ufs:
        filtros.append(Prospect.uf.in_(ufs))
    cidades = [item.strip() for item in cidade if item.strip()] if cidade else []
    if cidades:
        filtros.append(or_(*[Prospect.cidade.ilike(f"%{item}%") for item in cidades]))
    if cnae_principal:
        filtros.append(Prospect.cnae_principal == cnae_principal)
    if responsavel_id:
        filtros.append(Prospect.responsavel_id == responsavel_id)
    if campanha_id:
        filtros.append(Prospect.campanha_id == campanha_id)
    return filtros


async def _buscar_prospect(session: AsyncSession, prospect_id: int, organizacao_id: int) -> Prospect:
    prospect = (
        await session.execute(
            select(Prospect).where(Prospect.id == prospect_id, Prospect.organizacao_id == organizacao_id)
        )
    ).scalar_one_or_none()
    if prospect is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prospect não encontrado")
    return prospect


async def _prospect_duplicado(
    session: AsyncSession, organizacao_id: int, cnpj: str | None, telefone_digitos: str, email: str
) -> Prospect | None:
    """Camada 1 de dedup (seção B9): só contra prospects ainda "novo" -- os
    já resolvidos (rejeitado/duplicado/convertido) não bloqueiam reentrada."""
    condicoes = []
    if cnpj:
        condicoes.append(Prospect.cnpj == cnpj)
    if email:
        condicoes.append(func.lower(Prospect.email) == email)
    if telefone_digitos:
        condicoes.append(func.regexp_replace(Prospect.telefone, r"\D", "", "g") == telefone_digitos)
    if not condicoes:
        return None
    return (
        await session.execute(
            select(Prospect)
            .where(Prospect.organizacao_id == organizacao_id, Prospect.status == StatusProspect.NOVO, or_(*condicoes))
            .limit(1)
        )
    ).scalar_one_or_none()


async def _correspondencia_crm(
    session: AsyncSession, organizacao_id: int, cnpj: str | None, telefone_digitos: str, email: str
) -> tuple[int | None, int | None]:
    """Camada 2 de dedup: casa contra Lead/EmpresaCRM já existentes, para o
    prospect nascer sinalizado em vez de reabordar quem já é lead/cliente."""
    lead_id: int | None = None
    empresa_crm_id: int | None = None
    condicoes_lead = []
    if email:
        condicoes_lead.append(func.lower(Lead.email) == email)
    if telefone_digitos:
        condicoes_lead.append(func.regexp_replace(Lead.telefone, r"\D", "", "g") == telefone_digitos)
    if cnpj:
        condicoes_lead.append(func.regexp_replace(Lead.documento, r"\D", "", "g") == cnpj)
    if condicoes_lead:
        lead_id = (
            await session.execute(
                select(Lead.id)
                .where(Lead.organizacao_id == organizacao_id, Lead.arquivado_em.is_(None), or_(*condicoes_lead))
                .limit(1)
            )
        ).scalar_one_or_none()
    if cnpj:
        empresa_crm_id = (
            await session.execute(
                select(EmpresaCRM.id)
                .where(
                    EmpresaCRM.organizacao_id == organizacao_id,
                    func.regexp_replace(EmpresaCRM.documento, r"\D", "", "g") == cnpj,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
    return lead_id, empresa_crm_id


async def _esta_suprimido(session: AsyncSession, organizacao_id: int, cnpj: str | None, email: str) -> bool:
    """Achado FASE5-5 da auditoria (04/09/2026): opt-out de prospecção --
    quem está na lista de supressão nunca vira Prospect de novo nessa
    organização, mesmo reaparecendo numa nova importação/campanha."""
    condicoes = []
    if cnpj:
        condicoes.append(SupressaoProspeccao.cnpj == cnpj)
    if email:
        condicoes.append(SupressaoProspeccao.email == email)
    if not condicoes:
        return False
    resultado = await session.execute(
        select(SupressaoProspeccao.id)
        .where(SupressaoProspeccao.organizacao_id == organizacao_id, or_(*condicoes))
        .limit(1)
    )
    return resultado.scalar_one_or_none() is not None


async def _criar_prospect(
    session: AsyncSession,
    organizacao_id: int,
    dados: ProspectCreate,
    por: str,
    *,
    fonte_id: int | None = None,
    campanha_id: int | None = None,
) -> tuple[Prospect | None, str]:
    """Cria um Prospect aplicando as duas camadas de dedup e a lista de
    supressão (opt-out). Devolve (prospect, resultado), resultado em
    {"criado", "duplicado", "suprimido"} -- prospect é None quando suprimido."""
    telefone_digitos = _digitos(dados.telefone)
    email = (dados.email or "").lower()
    if await _esta_suprimido(session, organizacao_id, dados.cnpj, email):
        return None, "suprimido"
    existente = await _prospect_duplicado(session, organizacao_id, dados.cnpj, telefone_digitos, email)
    if existente is not None:
        return existente, "duplicado"

    lead_id, empresa_crm_id = await _correspondencia_crm(session, organizacao_id, dados.cnpj, telefone_digitos, email)
    prospect = Prospect(
        organizacao_id=organizacao_id,
        razao_social=dados.razao_social,
        nome_fantasia=dados.nome_fantasia,
        cnpj=dados.cnpj,
        cnae_principal=dados.cnae_principal,
        cnaes_secundarios=dados.cnaes_secundarios,
        porte=dados.porte,
        situacao_cadastral=dados.situacao_cadastral,
        data_abertura=dados.data_abertura,
        uf=dados.uf,
        cidade=dados.cidade,
        telefone=dados.telefone,
        email=dados.email,
        site=dados.site,
        status=StatusProspect.NOVO.value,
        empresa_crm_id=empresa_crm_id,
        fonte_id=fonte_id,
        campanha_id=campanha_id,
    )
    session.add(prospect)
    await session.flush()
    session.add(
        HistoricoStatusProspect(
            organizacao_id=organizacao_id, prospect_id=prospect.id, status=StatusProspect.NOVO.value, por=por
        )
    )
    return prospect, "criado"


@router.get("", response_model=ProspectListResponse)
async def listar_prospects(
    session: SessionDep,
    usuario: ProspeccaoViewDep,
    busca: Annotated[str | None, Query(max_length=200)] = None,
    status_prospect: Annotated[str | None, Query(alias="status")] = None,
    uf: Annotated[list[str] | None, Query(max_length=2)] = None,
    cidade: Annotated[list[str] | None, Query(max_length=120)] = None,
    cnae_principal: Annotated[str | None, Query(max_length=10)] = None,
    responsavel_id: Annotated[int | None, Query(ge=1)] = None,
    campanha_id: Annotated[int | None, Query(ge=1)] = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
    deslocamento: Annotated[int, Query(ge=0)] = 0,
) -> ProspectListResponse:
    # Achado do usuário: filtro de estado/cidade era de valor único --
    # agora aceita vários (?uf=SP&uf=RJ), a fonte de dados (cache nacional
    # do CNPJ/RFB) já cobre qualquer UF, era só o filtro que limitava.
    filtros = _filtros_prospects(
        usuario,
        busca,
        status_prospect,
        uf,
        cidade,
        cnae_principal,
        responsavel_id,
        campanha_id,
    )

    total = (await session.execute(select(func.count()).select_from(Prospect).where(*filtros))).scalar_one()
    itens = (
        (
            await session.execute(
                select(Prospect)
                .where(*filtros)
                .order_by(Prospect.criado_em.desc(), Prospect.id.desc())
                .limit(limite)
                .offset(deslocamento)
            )
        )
        .scalars()
        .all()
    )
    return ProspectListResponse(
        total=total, limite=limite, deslocamento=deslocamento, itens=[_prospect_response(item) for item in itens]
    )


@router.get("/exportar.csv")
async def exportar_prospects(
    request: Request,
    session: SessionDep,
    usuario: ProspeccaoExportDep,
    busca: Annotated[str | None, Query(max_length=200)] = None,
    status_prospect: Annotated[str | None, Query(alias="status")] = None,
    uf: Annotated[list[str] | None, Query(max_length=2)] = None,
    cidade: Annotated[list[str] | None, Query(max_length=120)] = None,
    cnae_principal: Annotated[str | None, Query(max_length=10)] = None,
    responsavel_id: Annotated[int | None, Query(ge=1)] = None,
    campanha_id: Annotated[int | None, Query(ge=1)] = None,
) -> StreamingResponse:
    """Exporta até 5.000 prospects visíveis à organização do usuário."""
    filtros = _filtros_prospects(
        usuario,
        busca,
        status_prospect,
        uf,
        cidade,
        cnae_principal,
        responsavel_id,
        campanha_id,
    )
    prospects = (
        (
            await session.execute(
                select(Prospect)
                .where(*filtros)
                .order_by(Prospect.criado_em.desc(), Prospect.id.desc())
                .limit(5000)
            )
        )
        .scalars()
        .all()
    )

    arquivo = io.StringIO()
    escritor = csv.writer(arquivo, delimiter=";")
    escritor.writerow(
        (
            "id",
            "razao_social",
            "nome_fantasia",
            "cnpj",
            "cnae_principal",
            "porte",
            "situacao_cadastral",
            "data_abertura",
            "uf",
            "cidade",
            "telefone",
            "email",
            "site",
            "status",
            "score",
            "campanha_id",
            "criado_em",
        )
    )
    for prospect in prospects:
        escritor.writerow(
            tuple(
                _valor_csv(valor)
                for valor in (
                    prospect.id,
                    prospect.razao_social,
                    prospect.nome_fantasia,
                    prospect.cnpj,
                    prospect.cnae_principal,
                    prospect.porte,
                    prospect.situacao_cadastral,
                    prospect.data_abertura,
                    prospect.uf,
                    prospect.cidade,
                    prospect.telefone,
                    prospect.email,
                    prospect.site,
                    prospect.status,
                    prospect.score,
                    prospect.campanha_id,
                    prospect.criado_em.isoformat(),
                )
            )
        )

    _auditar(
        session,
        request,
        usuario,
        "exportar_prospects",
        "prospects:csv",
        {
            "quantidade": len(prospects),
            "limite": 5000,
            "filtros": {
                "busca": busca,
                "status": status_prospect,
                "uf": uf or [],
                "cidade": cidade or [],
                "cnae_principal": cnae_principal,
                "responsavel_id": responsavel_id,
                "campanha_id": campanha_id,
            },
        },
    )
    await session.commit()
    conteudo = "\ufeff" + arquivo.getvalue()
    return StreamingResponse(
        iter((conteudo,)),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="prospects.csv"'},
    )


COLUNAS_XLSX = (
    ("Razão social", 38),
    ("Nome fantasia", 30),
    ("CNPJ", 20),
    ("CNAE", 12),
    ("Atividade (CNAE)", 42),
    ("Porte", 12),
    ("Situação cadastral", 18),
    ("Abertura", 12),
    ("UF", 6),
    ("Cidade", 22),
    ("Telefone", 18),
    ("E-mail", 30),
    ("Site", 28),
    ("Situação no radar", 18),
    ("Score", 8),
    ("Campanha", 10),
    ("Cadastrado em", 18),
)


def _cnpj_formatado(valor: str | None) -> str:
    digitos = _digitos(valor)
    if len(digitos) != 14:
        return valor or ""
    return f"{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:]}"


def _texto_para_excel(valor: object) -> str:
    """Remove os caracteres de controle que o formato XLSX proíbe (ex.: tabulação vertical vinda de importação)."""
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    return ILLEGAL_CHARACTERS_RE.sub("", "" if valor is None else str(valor))


def _celula_texto(planilha, linha: int, coluna: int, valor: object):
    """Grava como TEXTO: sem isso o Excel trataria um valor que começa com '=', '+', '-' ou '@' como fórmula."""
    celula = planilha.cell(row=linha, column=coluna, value=_texto_para_excel(valor))
    celula.data_type = "s"
    return celula


def montar_planilha_prospects(prospects: list[Prospect]) -> bytes:
    """Planilha Excel (.xlsx) com os dados das empresas: cabeçalho fixo, filtros e larguras legíveis."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    livro = Workbook()
    planilha = livro.active
    planilha.title = "Empresas"
    for coluna, (titulo, largura) in enumerate(COLUNAS_XLSX, start=1):
        celula = planilha.cell(row=1, column=coluna, value=titulo)
        celula.font = Font(bold=True, color="FFFFFF")
        celula.fill = PatternFill("solid", fgColor="1F6F54")
        celula.alignment = Alignment(vertical="center", wrap_text=True)
        planilha.column_dimensions[get_column_letter(coluna)].width = largura
    planilha.freeze_panes = "A2"
    for linha, prospect in enumerate(prospects, start=2):
        textos = (
            prospect.razao_social,
            prospect.nome_fantasia,
            _cnpj_formatado(prospect.cnpj),
            prospect.cnae_principal,
            descricao_cnae(prospect.cnae_principal),
            prospect.porte,
            prospect.situacao_cadastral,
        )
        for coluna, valor in enumerate(textos, start=1):
            _celula_texto(planilha, linha, coluna, valor)
        if prospect.data_abertura:
            planilha.cell(row=linha, column=8, value=prospect.data_abertura).number_format = "DD/MM/YYYY"
        for coluna, valor in enumerate(
            (prospect.uf, prospect.cidade, prospect.telefone, prospect.email, prospect.site, prospect.status), start=9
        ):
            _celula_texto(planilha, linha, coluna, valor)
        if prospect.score is not None:
            planilha.cell(row=linha, column=15, value=float(prospect.score)).number_format = "0.0"
        if prospect.campanha_id is not None:
            planilha.cell(row=linha, column=16, value=prospect.campanha_id)
        if prospect.criado_em is not None:
            local = prospect.criado_em.astimezone(FUSO_BRASIL).replace(tzinfo=None)  # o Excel não aceita fuso
            planilha.cell(row=linha, column=17, value=local).number_format = "DD/MM/YYYY HH:MM"
    planilha.auto_filter.ref = f"A1:{get_column_letter(len(COLUNAS_XLSX))}{max(len(prospects) + 1, 2)}"
    saida = io.BytesIO()
    livro.save(saida)
    return saida.getvalue()


@router.get("/exportar.xlsx")
async def exportar_prospects_excel(
    request: Request,
    session: SessionDep,
    usuario: ProspeccaoExportDep,
    busca: Annotated[str | None, Query(max_length=200)] = None,
    status_prospect: Annotated[str | None, Query(alias="status")] = None,
    uf: Annotated[list[str] | None, Query(max_length=2)] = None,
    cidade: Annotated[list[str] | None, Query(max_length=120)] = None,
    cnae_principal: Annotated[str | None, Query(max_length=10)] = None,
    responsavel_id: Annotated[int | None, Query(ge=1)] = None,
    campanha_id: Annotated[int | None, Query(ge=1)] = None,
) -> Response:
    """Exporta para Excel até 5.000 empresas visíveis à organização do usuário, com os mesmos filtros da tela."""
    filtros = _filtros_prospects(
        usuario, busca, status_prospect, uf, cidade, cnae_principal, responsavel_id, campanha_id
    )
    prospects = (
        (
            await session.execute(
                select(Prospect)
                .where(*filtros)
                .order_by(Prospect.criado_em.desc(), Prospect.id.desc())
                .limit(5000)
            )
        )
        .scalars()
        .all()
    )
    conteudo = montar_planilha_prospects(list(prospects))
    _auditar(
        session,
        request,
        usuario,
        "exportar_prospects",
        "prospects:xlsx",
        {
            "quantidade": len(prospects),
            "limite": 5000,
            "filtros": {
                "busca": busca,
                "status": status_prospect,
                "uf": uf or [],
                "cidade": cidade or [],
                "cnae_principal": cnae_principal,
                "responsavel_id": responsavel_id,
                "campanha_id": campanha_id,
            },
        },
    )
    await session.commit()
    nome = f"empresas-prospeccao-{datetime.now(UTC).astimezone(FUSO_BRASIL):%Y-%m-%d}.xlsx"
    return Response(
        content=conteudo,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nome}"', "Cache-Control": "no-store"},
    )


# --- Fase 1 do roadmap pos-auditoria do CRM (06/09/2026): central de
# duplicidades e mesclagem assistida -- Prospect.duplicado_de_id e
# StatusProspect.DUPLICADO existiam desde a Fase 1 do Radar (03/09/2026) mas
# nenhum codigo os escrevia (achado da auditoria completa do CRM,
# publicada em 06/09/2026). Escopo desta entrega: so Prospect -- Lead ja
# tem sua propria dedup na criacao (ver _prospect_duplicado acima e
# app/api/leads.py), mas nao tinha tela de revisao/merge para casos que a
# dedup automatica na entrada nao pegou (ex.: telefone cadastrado depois).

STATUS_ATIVOS_PARA_DUPLICATA = (StatusProspect.NOVO.value, StatusProspect.APROVADO.value)


async def _duplicatas_por(
    session: AsyncSession, organizacao_id: int, expressao, criterio: str
) -> list[GrupoDuplicataProspect]:
    """Agrupa prospects ainda acionaveis (novo/aprovado) que compartilham o
    mesmo valor normalizado de `expressao` -- so relevante quando 2+
    prospects caem na mesma chave. Agrupamento feito em Python (nao HAVING
    no SQL) porque `expressao` pode ser uma coluna computada (ex.: digitos
    do telefone), mais simples de reconciliar com os objetos ORM assim."""
    linhas = (
        await session.execute(
            select(expressao.label("chave"), Prospect)
            .where(
                Prospect.organizacao_id == organizacao_id,
                Prospect.status.in_(STATUS_ATIVOS_PARA_DUPLICATA),
                expressao.isnot(None),
                expressao != "",
            )
            .order_by(expressao, Prospect.criado_em.asc())
        )
    ).all()
    agrupado: dict[str, list[Prospect]] = {}
    for chave, prospect in linhas:
        agrupado.setdefault(chave, []).append(prospect)
    return [
        GrupoDuplicataProspect(criterio=criterio, valor=chave, itens=[_prospect_response(p) for p in itens])
        for chave, itens in agrupado.items()
        if len(itens) > 1
    ]


@router.get("/duplicatas", response_model=DuplicatasProspectResponse)
async def listar_duplicatas_prospect(session: SessionDep, usuario: ProspeccaoViewDep) -> DuplicatasProspectResponse:
    org = usuario.organizacao_id
    grupos = [
        *(await _duplicatas_por(session, org, Prospect.cnpj, "cnpj")),
        *(await _duplicatas_por(session, org, func.lower(Prospect.email), "email")),
        *(await _duplicatas_por(session, org, func.regexp_replace(Prospect.telefone, r"\D", "", "g"), "telefone")),
    ]
    return DuplicatasProspectResponse(grupos=grupos)


# Campos preenchidos no sobrevivente só quando estiverem vazios -- a fusão
# nunca sobrescreve um dado que o operador já confirmou no primário, só
# completa o que falta a partir do duplicado (mesclagem assistida, não
# substituição cega).
CAMPOS_PREENCHIVEIS_NA_MESCLA = (
    "cnpj",
    "nome_fantasia",
    "cnae_principal",
    "porte",
    "situacao_cadastral",
    "data_abertura",
    "uf",
    "cidade",
    "telefone",
    "email",
    "site",
)


@router.post("/{primario_id}/mesclar", response_model=ProspectResponse)
async def mesclar_prospect(
    primario_id: int, dados: MesclarProspectRequest, request: Request, session: SessionDep, usuario: ProspeccaoManageDep
) -> ProspectResponse:
    if primario_id == dados.duplicado_id:
        raise HTTPException(422, "Não é possível mesclar um prospect com ele mesmo.")
    primario = await _buscar_prospect(session, primario_id, usuario.organizacao_id)
    duplicado = await _buscar_prospect(session, dados.duplicado_id, usuario.organizacao_id)
    if duplicado.status == StatusProspect.CONVERTIDO_LEAD.value:
        raise HTTPException(422, "Este prospect já foi convertido em lead -- não pode ser mesclado como duplicado.")
    if duplicado.status == StatusProspect.DUPLICADO.value:
        raise HTTPException(422, "Este prospect já foi mesclado anteriormente.")

    campos_preenchidos = []
    for campo in CAMPOS_PREENCHIVEIS_NA_MESCLA:
        if getattr(primario, campo) in (None, "") and getattr(duplicado, campo) not in (None, ""):
            setattr(primario, campo, getattr(duplicado, campo))
            campos_preenchidos.append(campo)

    for modelo in (ProspectTriagem, ProspectEnriquecimento, HistoricoStatusProspect):
        await session.execute(update(modelo).where(modelo.prospect_id == duplicado.id).values(prospect_id=primario.id))

    duplicado.duplicado_de_id = primario.id
    duplicado.status = StatusProspect.DUPLICADO.value
    session.add(
        HistoricoStatusProspect(
            organizacao_id=usuario.organizacao_id,
            prospect_id=duplicado.id,
            status=StatusProspect.DUPLICADO.value,
            por=usuario.nome or "sistema",
        )
    )
    _auditar(
        session,
        request,
        usuario,
        "mesclar_prospect",
        f"prospect:{primario.id}",
        {"duplicado_id": duplicado.id, "campos_preenchidos": campos_preenchidos},
    )
    await session.commit()
    await session.refresh(primario)
    return _prospect_response(primario)


# --- Primeiro contato com o prospect ---------------------------------------
#
# Um prospect por vez, sempre revisado por uma pessoa. E-mail sai pelo SMTP da
# plataforma; WhatsApp só abre a conversa (wa.me) no aparelho de quem atende --
# o sistema não envia, apenas registra.

STATUS_COM_PRIMEIRO_CONTATO = (StatusProspect.NOVO.value, StatusProspect.APROVADO.value)
AVISO_SAIDA_CONTATO = "Se não quiser receber novos contatos, é só responder SAIR."


def _mensagem_primeiro_contato(prospect: Prospect, org: Organizacao | None) -> tuple[str, str]:
    empresa = prospect.nome_fantasia or prospect.razao_social
    assunto = f"A marca da {empresa} está protegida?"[:200]
    corpo = (
        f"Olá! Falo com o responsável pela {empresa}?\n\n"
        "Sou da {{organizacao.nome}} e trabalhamos com registro de marcas no INPI. "
        "Encontramos sua empresa nos dados públicos do CNPJ e gostaríamos de saber se o nome "
        "que vocês usam já está registrado.\n\n"
        "Se fizer sentido, podemos fazer uma pesquisa inicial e explicar os próximos passos. "
        "Podemos conversar?\n\n"
        "{{organizacao.nome}}\n{{organizacao.telefone}}\n\n"
        f"{AVISO_SAIDA_CONTATO}"
    )
    return assunto, substituir_placeholders_organizacao(corpo, org)


async def _bloqueio_primeiro_contato(session: AsyncSession, prospect: Prospect) -> str | None:
    """Por que este prospect não pode ser abordado em nenhum canal (None = pode)."""
    if prospect.status not in STATUS_COM_PRIMEIRO_CONTATO:
        if prospect.status == StatusProspect.CONVERTIDO_LEAD.value:
            return "Este prospect já virou lead: faça o contato pela tela de Leads."
        return "Este prospect foi descartado ou marcado como duplicado."
    if prospect.empresa_crm_id or prospect.lead_id:
        return "Esta empresa já é lead ou cliente no CRM."
    if await _esta_suprimido(session, prospect.organizacao_id, prospect.cnpj, (prospect.email or "").lower()):
        return "Este CNPJ/e-mail está na lista de supressão (opt-out)."
    # Os vínculos gravados no prospect não bastam: o lead casado na entrada não é guardado, e o lead ou
    # cliente pode ter sido criado depois. Confere o CRM de agora.
    lead_id, empresa_crm_id = await _correspondencia_crm(
        session,
        prospect.organizacao_id,
        prospect.cnpj,
        _digitos(prospect.telefone),
        (prospect.email or "").lower(),
    )
    if lead_id or empresa_crm_id:
        return "Esta empresa já é lead ou cliente no CRM."
    return None


async def _whatsapp_do_prospect(session: AsyncSession, prospect: Prospect) -> str | None:
    """Celular pronto para o wa.me, ou None se não houver ou se o número pediu para sair."""
    numero = normalizar_telefone(prospect.telefone)
    if numero is None:
        return None
    permitido, _ = await verificar_permissao_envio(session, prospect.organizacao_id, "prospeccao", numero)
    return numero if permitido else None


async def _contatos_anteriores(session: AsyncSession, prospect: Prospect) -> list[HistoricoStatusProspect]:
    return list(
        (
            await session.execute(
                select(HistoricoStatusProspect)
                .where(
                    HistoricoStatusProspect.organizacao_id == prospect.organizacao_id,
                    HistoricoStatusProspect.prospect_id == prospect.id,
                    HistoricoStatusProspect.status.in_(("contato_email", "contato_whatsapp")),
                )
                .order_by(HistoricoStatusProspect.entrou_em.asc())
            )
        )
        .scalars()
        .all()
    )


@router.get("/{prospect_id}/primeiro-contato")
async def preparar_primeiro_contato(prospect_id: int, session: SessionDep, usuario: ProspeccaoManageDep) -> dict:
    prospect = await _buscar_prospect(session, prospect_id, usuario.organizacao_id)
    bloqueio = await _bloqueio_primeiro_contato(session, prospect)
    org = await session.get(Organizacao, usuario.organizacao_id)
    assunto, mensagem = _mensagem_primeiro_contato(prospect, org)
    return {
        "bloqueio": bloqueio,
        "assunto": assunto,
        "mensagem": mensagem,
        "email": None if bloqueio else prospect.email,
        "email_habilitado": get_settings().email_enabled,
        "whatsapp": None if bloqueio else await _whatsapp_do_prospect(session, prospect),
        "contatos": [
            {"canal": item.status.removeprefix("contato_"), "em": item.entrou_em, "por": item.por}
            for item in await _contatos_anteriores(session, prospect)
        ],
    }


@router.post("/{prospect_id}/primeiro-contato", status_code=status.HTTP_201_CREATED)
async def registrar_primeiro_contato(
    prospect_id: int,
    dados: PrimeiroContatoRequest,
    request: Request,
    session: SessionDep,
    usuario: ProspeccaoManageDep,
) -> dict:
    _aplicar_limite_radar(_limitar_primeiro_contato, usuario)
    prospect = await _buscar_prospect(session, prospect_id, usuario.organizacao_id)
    bloqueio = await _bloqueio_primeiro_contato(session, prospect)
    if bloqueio:
        raise HTTPException(422, bloqueio)
    texto = dados.mensagem.strip()
    if "SAIR" not in texto:
        texto = f"{texto}\n\n{AVISO_SAIDA_CONTATO}"

    link = None
    if dados.canal == "whatsapp":
        numero = await _whatsapp_do_prospect(session, prospect)
        if numero is None:
            raise HTTPException(422, "Sem celular válido, ou o número pediu para não ser contatado.")
        link = f"https://wa.me/{numero}?text={quote(texto)}"
    else:
        if not prospect.email:
            raise HTTPException(422, "Este prospect não tem e-mail.")
        if not dados.assunto or not dados.assunto.strip():
            raise HTTPException(422, "Informe o assunto do e-mail.")
        org = await session.get(Organizacao, usuario.organizacao_id)
        marca = marca_organizacao(org) if org else None
        try:
            await enviar_email_prospeccao_lead(
                prospect.email,
                dados.assunto.strip(),
                texto,
                reply_to=usuario.email,
                organizacao_nome=marca["nome"] if marca and marca["propria"] else None,
            )
        except Exception as exc:
            if erro_cota_diaria_email(exc):
                raise HTTPException(429, "Limite diário do provedor de e-mail atingido.") from exc
            raise HTTPException(502, "Não foi possível enviar o e-mail agora. Tente novamente.") from exc

    session.add(
        HistoricoStatusProspect(
            organizacao_id=usuario.organizacao_id,
            prospect_id=prospect.id,
            status=f"contato_{dados.canal}",
            por=usuario.nome or "sistema",
        )
    )
    _auditar(session, request, usuario, "primeiro_contato", f"prospect:{prospect.id}", {"canal": dados.canal})
    await session.commit()
    return {"canal": dados.canal, "link": link}


@router.get("/{prospect_id}", response_model=ProspectResponse)
async def detalhar_prospect(prospect_id: int, session: SessionDep, usuario: ProspeccaoViewDep) -> ProspectResponse:
    prospect = await _buscar_prospect(session, prospect_id, usuario.organizacao_id)
    return _prospect_response(prospect)


@router.get("/{prospect_id}/timeline")
async def timeline_prospect(prospect_id: int, session: SessionDep, usuario: ProspeccaoViewDep) -> dict:
    await _buscar_prospect(session, prospect_id, usuario.organizacao_id)
    eventos = (
        (
            await session.execute(
                select(HistoricoStatusProspect)
                .where(
                    HistoricoStatusProspect.organizacao_id == usuario.organizacao_id,
                    HistoricoStatusProspect.prospect_id == prospect_id,
                )
                .order_by(HistoricoStatusProspect.entrou_em.asc())
            )
        )
        .scalars()
        .all()
    )
    return {
        "itens": [
            {"status": evento.status, "entrou_em": evento.entrou_em, "por": evento.por} for evento in eventos
        ]
    }


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ProspectResponse)
async def criar_prospect(
    dados: ProspectCreate, request: Request, session: SessionDep, usuario: ProspeccaoManageDep
) -> ProspectResponse:
    _aplicar_limite_radar(_limitar_cadastro_manual, usuario)
    prospect, resultado = await _criar_prospect(session, usuario.organizacao_id, dados, usuario.nome or "sistema")
    if prospect is None:
        raise HTTPException(422, "Este CNPJ/e-mail está na lista de supressão de prospecção (opt-out).")
    _auditar(
        session,
        request,
        usuario,
        "criar_prospect",
        f"prospect:{prospect.id}",
        {"resultado": resultado, "razao_social": dados.razao_social},
    )
    await session.commit()
    await session.refresh(prospect)
    return _prospect_response(prospect)


@router.patch("/{prospect_id}", response_model=ProspectResponse)
async def atualizar_status_prospect(
    prospect_id: int, dados: ProspectStatusUpdate, request: Request, session: SessionDep, usuario: ProspeccaoManageDep
) -> ProspectResponse:
    prospect = await _buscar_prospect(session, prospect_id, usuario.organizacao_id)
    if prospect.status != StatusProspect.NOVO.value:
        raise HTTPException(422, f"Prospect já foi processado (status atual: {prospect.status}).")
    if dados.motivo_descarte not in MOTIVOS_DESCARTE_PROSPECT:
        raise HTTPException(422, f"Motivo de descarte inválido. Use um de: {', '.join(MOTIVOS_DESCARTE_PROSPECT)}.")
    prospect.status = StatusProspect.REJEITADO.value
    prospect.motivo_descarte = dados.motivo_descarte
    session.add(
        HistoricoStatusProspect(
            organizacao_id=usuario.organizacao_id,
            prospect_id=prospect.id,
            status=StatusProspect.REJEITADO.value,
            por=usuario.nome or "sistema",
        )
    )
    _auditar(
        session,
        request,
        usuario,
        "rejeitar_prospect",
        f"prospect:{prospect.id}",
        {"motivo_descarte": dados.motivo_descarte},
    )
    await session.commit()
    await session.refresh(prospect)
    return _prospect_response(prospect)


COLUNAS_RAZAO_SOCIAL = ("razaosocial", "razao", "nome", "empresa")
COLUNAS_NOME_FANTASIA = ("fantasia", "apelido")
COLUNAS_CNPJ = ("cnpj",)
COLUNAS_CNAE = ("cnae",)
COLUNAS_PORTE = ("porte",)
COLUNAS_UF = ("uf", "estado")
COLUNAS_CIDADE = ("cidade", "municipio")
COLUNAS_TELEFONE_PROSPECT = ("telefone", "fone", "celular", "whatsapp")
COLUNAS_EMAIL_PROSPECT = ("email",)
COLUNAS_SITE = ("site", "website")


@router.post("/importar", status_code=status.HTTP_201_CREATED)
async def importar_prospects(
    request: Request, session: SessionDep, usuario: ProspeccaoManageDep, arquivo: Annotated[UploadFile, File()]
) -> dict:
    """Importação manual (CSV/XLSX) de prospects -- fonte externa "importacao_manual".

    Colunas reconhecidas (cabeçalho, sem acento/maiúsculas): razaosocial
    (obrigatória), fantasia, cnpj, cnae, porte, uf, cidade, telefone, email, site.
    """
    _aplicar_limite_radar(_limitar_importacao, usuario)
    conteudo = await arquivo.read()
    if not conteudo:
        raise HTTPException(400, "Arquivo vazio.")
    if len(conteudo) > TAMANHO_MAXIMO_IMPORTACAO:
        raise HTTPException(413, "Arquivo muito grande (máximo 5 MB).")
    # Achado da varredura ampla do sistema (18/09/2026): este era um dos
    # poucos endpoints de upload sem a varredura antivírus já usada em
    # app/api/portal_cliente.py/app/api/atualizacoes.py.
    await escanear_upload_ou_rejeitar(conteudo)
    registros = ler_planilha(conteudo, arquivo.filename or "")
    if not registros:
        raise HTTPException(400, "Planilha vazia ou sem cabeçalho reconhecível. Inclua uma coluna 'razaosocial'.")

    criados = 0
    duplicados = 0
    invalidos = 0
    suprimidos = 0
    for registro in registros:
        razao_social = valor_coluna(registro, COLUNAS_RAZAO_SOCIAL)
        if not razao_social:
            invalidos += 1
            continue
        try:
            dados = ProspectCreate(
                razao_social=razao_social,
                nome_fantasia=valor_coluna(registro, COLUNAS_NOME_FANTASIA),
                cnpj=valor_coluna(registro, COLUNAS_CNPJ),
                cnae_principal=valor_coluna(registro, COLUNAS_CNAE),
                porte=valor_coluna(registro, COLUNAS_PORTE),
                uf=valor_coluna(registro, COLUNAS_UF),
                cidade=valor_coluna(registro, COLUNAS_CIDADE),
                telefone=valor_coluna(registro, COLUNAS_TELEFONE_PROSPECT),
                email=valor_coluna(registro, COLUNAS_EMAIL_PROSPECT),
                site=valor_coluna(registro, COLUNAS_SITE),
            )
        except ValueError:
            invalidos += 1
            continue
        _, resultado_item = await _criar_prospect(session, usuario.organizacao_id, dados, usuario.nome or "sistema")
        if resultado_item == "criado":
            criados += 1
        elif resultado_item == "suprimido":
            suprimidos += 1
        else:
            duplicados += 1

    resultado = {
        "total_linhas": len(registros),
        "criados": criados,
        "duplicados": duplicados,
        "invalidos": invalidos,
        "suprimidos": suprimidos,
    }
    _auditar(session, request, usuario, "importar_prospects", f"prospects:importacao:{arquivo.filename}", resultado)
    await session.commit()
    return resultado


@router.post("/{prospect_id}/converter-lead", status_code=status.HTTP_201_CREATED)
async def converter_prospect_em_lead(
    prospect_id: int, request: Request, session: SessionDep, usuario: ProspeccaoConvertDep
) -> dict:
    # Achado FASE5-9 da auditoria (04/09/2026): permitia converter direto de
    # "novo" -- ou seja, sem NUNCA ter passado por aprovar_prospect (manual)
    # nem pela aprovação automática auditada em app/worker.py (que exige
    # politica.aprovacao_automatica_ativa explicitamente ligada). Corrigido:
    # só converte quem já está "aprovado", por um dos dois caminhos.
    prospect = await _buscar_prospect(session, prospect_id, usuario.organizacao_id)
    if prospect.status != StatusProspect.APROVADO.value:
        raise HTTPException(
            422,
            f"Prospect precisa estar aprovado antes de virar lead (status atual: {prospect.status}). "
            "Aprove manualmente ou habilite a aprovação automática por score na política de prospecção.",
        )
    if not prospect.email and not prospect.telefone:
        raise HTTPException(422, "Prospect sem e-mail ou telefone não pode virar lead.")

    email = (prospect.email or "").lower()
    telefone_digitos = _digitos(prospect.telefone)
    condicoes = []
    if email:
        condicoes.append(func.lower(Lead.email) == email)
    if telefone_digitos:
        condicoes.append(func.regexp_replace(Lead.telefone, r"\D", "", "g") == telefone_digitos)
    existente = (
        await session.execute(
            select(Lead)
            .where(Lead.organizacao_id == usuario.organizacao_id, Lead.arquivado_em.is_(None), or_(*condicoes))
            .limit(1)
        )
    ).scalar_one_or_none()

    if existente is not None:
        lead = existente
        criado_novo = False
    else:
        lead = Lead(
            organizacao_id=usuario.organizacao_id,
            nome=prospect.razao_social,
            email=prospect.email or "",
            telefone=prospect.telefone or "",
            empresa=prospect.nome_fantasia or prospect.razao_social,
            documento=prospect.cnpj,
            marca="",
            origem="prospeccao",
            aceite_privacidade=True,
            status=StatusLead.NOVO,
            responsavel_id=prospect.responsavel_id,
        )
        registrar_consentimento_prospeccao_comercial(lead, usuario.id)
        session.add(lead)
        await _garantir_proxima_acao_padrao(session, lead)
        criado_novo = True

    await session.flush()

    # Achado do usuário (08/09/2026): leads vindos da prospecção nunca têm
    # nenhuma PesquisaMarca (a triagem automática de marca -- app.
    # prospeccao_triagem -- é uma entidade separada, indicativa, que nunca
    # virou pesquisa formal). Isso fazia o lead desaparecer da tela de Leads
    # (visão "Por pesquisa"), e exigiria pesquisar manualmente, cliente por
    # cliente, pra ele aparecer. Reaproveita a triagem mais recente do
    # prospect quando existe (marca já pesquisada, sem rodar o motor de
    # busca de novo); quando o prospect nunca foi triado (achado numa
    # conversão real: nem todo prospect passa por "Triar marca" antes de
    # aprovar/converter), usa a mesma extração de marca candidata da
    # triagem (nome fantasia, ou razão social sem sufixos societários) --
    # a pesquisa nasce igual, só quem calcula os resultados é a Central de
    # Análise ao abrir. Estado DRAFT, mesma revisão humana obrigatória de
    # qualquer pesquisa antes de virar relatório; só evita a digitação
    # manual, não pula nenhuma etapa de análise.
    triagem_mais_recente = (
        await session.execute(
            select(ProspectTriagem)
            .where(ProspectTriagem.prospect_id == prospect.id)
            .order_by(ProspectTriagem.criado_em.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    marca_candidata = (
        triagem_mais_recente.marca_pesquisada
        if triagem_mais_recente is not None
        else extrair_marca_candidata(prospect.razao_social, prospect.nome_fantasia)
    )
    if marca_candidata and len(marca_candidata) >= 2:
        original_id = await detectar_pesquisa_duplicada(
            session, usuario.organizacao_id, lead.id, marca_candidata, classe_nice=None
        )
        if original_id is None:
            session.add(
                PesquisaMarca(
                    organizacao_id=usuario.organizacao_id,
                    lead_id=lead.id,
                    marca=marca_candidata[:200],
                    tipo_pesquisa="completa",
                    analysis_notes="Pesquisa criada automaticamente ao converter o prospect em lead "
                    "(Radar de Prospecção) -- ainda pendente de revisão humana, como qualquer outra "
                    "pesquisa.",
                )
            )

    prospect.lead_id = lead.id
    prospect.status = StatusProspect.CONVERTIDO_LEAD.value
    session.add(
        HistoricoStatusProspect(
            organizacao_id=usuario.organizacao_id,
            prospect_id=prospect.id,
            status=StatusProspect.CONVERTIDO_LEAD.value,
            por=usuario.nome or "sistema",
        )
    )
    _auditar(
        session,
        request,
        usuario,
        "converter_prospect",
        f"prospect:{prospect.id}",
        {"lead_id": lead.id, "criado_novo": criado_novo},
    )
    await session.commit()
    if criado_novo:
        # IA em sombra (captação de leads): qualificação gerada uma única
        # vez, só para lead genuinamente novo -- reconciliar com um lead já
        # existente não é uma nova captação.
        await enfileirar_qualificacao_ia_se_ativa(session, lead)
    return {"lead_id": lead.id, "criado_novo": criado_novo}


# --- Fase 2 do Radar de Prospecção (03/09/2026) -- fontes e campanhas ------
#
# A fonte "cnae_publico" (Dados Abertos do CNPJ/RFB) não precisa ser criada
# manualmente pelo usuário -- é a única fonte automática que existe por
# enquanto, então nasce sozinha na primeira campanha da organização.


async def obter_ou_criar_fonte_cnae_publico(session: AsyncSession, organizacao_id: int) -> ProspectFonte:
    fonte = (
        await session.execute(
            select(ProspectFonte).where(
                ProspectFonte.organizacao_id == organizacao_id, ProspectFonte.tipo == "cnae_publico"
            )
        )
    ).scalar_one_or_none()
    if fonte is None:
        fonte = ProspectFonte(
            organizacao_id=organizacao_id, tipo="cnae_publico", nome="Dados Abertos do CNPJ (Receita Federal)"
        )
        session.add(fonte)
        await session.flush()
    return fonte


async def _contagem_prospects_por_campanha(session: AsyncSession, organizacao_id: int, campanha_ids: list[int]) -> dict[int, int]:
    if not campanha_ids:
        return {}
    linhas = await session.execute(
        select(Prospect.campanha_id, func.count())
        .where(Prospect.organizacao_id == organizacao_id, Prospect.campanha_id.in_(campanha_ids))
        .group_by(Prospect.campanha_id)
    )
    return dict(linhas.all())


@router_campanhas.get("/campanhas", response_model=CampanhaProspeccaoListResponse)
async def listar_campanhas(session: SessionDep, usuario: ProspeccaoViewDep) -> CampanhaProspeccaoListResponse:
    total = (
        await session.execute(
            select(func.count()).select_from(CampanhaProspeccao).where(CampanhaProspeccao.organizacao_id == usuario.organizacao_id)
        )
    ).scalar_one()
    campanhas = (
        (
            await session.execute(
                select(CampanhaProspeccao)
                .where(CampanhaProspeccao.organizacao_id == usuario.organizacao_id)
                .order_by(CampanhaProspeccao.criado_em.desc())
            )
        )
        .scalars()
        .all()
    )
    contagens = await _contagem_prospects_por_campanha(session, usuario.organizacao_id, [c.id for c in campanhas])
    itens = []
    for campanha in campanhas:
        dados = CampanhaProspeccaoResponse.model_validate(campanha)
        dados.prospects_gerados = contagens.get(campanha.id, 0)
        itens.append(dados)
    return CampanhaProspeccaoListResponse(total=total, itens=itens)


@router_campanhas.get("/campanhas/{campanha_id}", response_model=CampanhaProspeccaoResponse)
async def detalhar_campanha(campanha_id: int, session: SessionDep, usuario: ProspeccaoViewDep) -> CampanhaProspeccaoResponse:
    campanha = (
        await session.execute(
            select(CampanhaProspeccao).where(
                CampanhaProspeccao.id == campanha_id, CampanhaProspeccao.organizacao_id == usuario.organizacao_id
            )
        )
    ).scalar_one_or_none()
    if campanha is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Campanha não encontrada")
    contagens = await _contagem_prospects_por_campanha(session, usuario.organizacao_id, [campanha.id])
    dados = CampanhaProspeccaoResponse.model_validate(campanha)
    dados.prospects_gerados = contagens.get(campanha.id, 0)
    return dados


@router_campanhas.post("/campanhas", status_code=status.HTTP_201_CREATED, response_model=CampanhaProspeccaoResponse)
async def criar_campanha(
    dados: CampanhaProspeccaoCreate, request: Request, session: SessionDep, usuario: ProspeccaoManageDep
) -> CampanhaProspeccaoResponse:
    _aplicar_limite_radar(_limitar_campanhas, usuario)
    campanha = CampanhaProspeccao(
        organizacao_id=usuario.organizacao_id,
        nome=dados.nome,
        descricao=dados.descricao,
        criterios_busca=dados.criterios_busca.model_dump(mode="json", exclude_none=True),
        status="rascunho",
        meta_prospects=dados.meta_prospects,
        criado_por=usuario.nome or "sistema",
    )
    session.add(campanha)
    _auditar(session, request, usuario, "criar_campanha_prospeccao", "campanha:nova", {"nome": dados.nome})
    await session.commit()
    await session.refresh(campanha)
    return CampanhaProspeccaoResponse.model_validate(campanha)


@router_campanhas.delete("/campanhas/{campanha_id}", status_code=status.HTTP_204_NO_CONTENT)
async def excluir_campanha(
    campanha_id: int,
    request: Request,
    session: SessionDep,
    usuario: ProspeccaoManageDep,
    excluir_prospects: Annotated[bool, Query()] = False,
) -> None:
    """Exclui a campanha. Por padrão os prospects já gerados por ela não são apagados --
    só perdem o vínculo (fk_prospects_campanha_id é ON DELETE SET NULL),
    continuam no radar normalmente. Com ``excluir_prospects=true`` as empresas coletadas
    pela campanha também são excluídas, EXCETO as que já viraram lead ou empresa do CRM
    (essas ficam: o trabalho comercial delas não se perde). Bloqueado enquanto a coleta
    está em andamento (status "ativa") para não apagar a campanha embaixo de um job
    que ainda vai tentar atualizá-la."""
    campanha = (
        await session.execute(
            select(CampanhaProspeccao).where(
                CampanhaProspeccao.id == campanha_id, CampanhaProspeccao.organizacao_id == usuario.organizacao_id
            )
        )
    ).scalar_one_or_none()
    if campanha is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Campanha não encontrada")
    if campanha.status == "ativa":
        raise HTTPException(422, "Não é possível excluir uma campanha com coleta em andamento.")
    excluidos = mantidos = 0
    if excluir_prospects:
        # Antes de apagar a campanha: depois dela o vínculo (campanha_id) vira nulo e não dá mais para achá-los.
        da_campanha = (Prospect.organizacao_id == usuario.organizacao_id, Prospect.campanha_id == campanha.id)
        mantidos = (
            await session.execute(
                select(func.count())
                .select_from(Prospect)
                .where(
                    *da_campanha,
                    or_(
                        Prospect.lead_id.is_not(None),
                        Prospect.empresa_crm_id.is_not(None),
                        Prospect.status == StatusProspect.CONVERTIDO_LEAD.value,
                    ),
                )
            )
        ).scalar_one()
        resultado = await session.execute(
            delete(Prospect)
            .where(
                *da_campanha,
                Prospect.lead_id.is_(None),
                Prospect.empresa_crm_id.is_(None),
                Prospect.status != StatusProspect.CONVERTIDO_LEAD.value,
            )
            .execution_options(synchronize_session=False)
        )
        excluidos = resultado.rowcount or 0
    _auditar(
        session,
        request,
        usuario,
        "excluir_campanha_prospeccao",
        f"campanha:{campanha.id}",
        {"nome": campanha.nome, "prospects_excluidos": excluidos, "prospects_preservados": mantidos},
    )
    await session.delete(campanha)
    await session.commit()


@router_campanhas.post("/campanhas/{campanha_id}/cancelar")
async def cancelar_campanha(
    campanha_id: int, request: Request, session: SessionDep, usuario: ProspeccaoManageDep
) -> CampanhaProspeccaoResponse:
    """Interrompe manualmente uma campanha em coleta.

    Achado do usuário (13/09/2026): o job de coleta (app/worker.py) só
    tirava a campanha do status "ativa" ao terminar o laço com sucesso --
    se o worker travasse, morresse ou lançasse uma exceção não tratada no
    meio da coleta, a campanha ficava "ativa" para sempre, e o botão
    "Excluir" (bloqueado nesse status de propósito, para não apagar uma
    campanha embaixo de um job que ainda vai tentar atualizá-la) não tinha
    como ser destravado. Esta rota dá essa saída manual; o worker também
    passou a se auto-recuperar de exceções (ver processar() em
    app/worker.py), mas isso não cobre um processo morto sem chance de
    rodar o `except`."""
    campanha = (
        await session.execute(
            select(CampanhaProspeccao).where(
                CampanhaProspeccao.id == campanha_id, CampanhaProspeccao.organizacao_id == usuario.organizacao_id
            )
        )
    ).scalar_one_or_none()
    if campanha is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Campanha não encontrada")
    if campanha.status != "ativa":
        raise HTTPException(422, "Esta campanha não está em coleta no momento.")
    campanha.status = "pausada"
    campanha.encerrada_em = datetime.now(UTC)
    _auditar(session, request, usuario, "cancelar_campanha_prospeccao", f"campanha:{campanha.id}", {"nome": campanha.nome})
    await session.commit()
    await session.refresh(campanha)
    return CampanhaProspeccaoResponse.model_validate(campanha)


@router_campanhas.post("/campanhas/{campanha_id}/coletar", status_code=status.HTTP_202_ACCEPTED)
async def coletar_campanha(
    campanha_id: int, request: Request, session: SessionDep, usuario: ProspeccaoManageDep
) -> dict:
    """Enfileira a coleta -- não roda na hora. A RFB não é uma API de consulta
    sob demanda: quem gera os prospects é o job (app/worker.py), consultando
    o cache local já pronto (ver migrations/.../98czgjqcsywi_...py)."""
    _aplicar_limite_radar(_limitar_campanhas, usuario)
    campanha = (
        await session.execute(
            select(CampanhaProspeccao).where(
                CampanhaProspeccao.id == campanha_id, CampanhaProspeccao.organizacao_id == usuario.organizacao_id
            )
        )
    ).scalar_one_or_none()
    if campanha is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Campanha não encontrada")
    if campanha.status == "ativa":
        raise HTTPException(422, "Campanha já está sendo coletada.")
    if campanha.status not in ("rascunho", "pausada", "concluida"):
        raise HTTPException(422, f"Campanha não pode ser coletada no status atual: {campanha.status}.")

    # Uma campanha concluída pode ser executada novamente depois que o cache da
    # RFB for atualizado ou seus filtros forem corrigidos. A data da conclusão
    # anterior diferencia o novo job do primeiro disparo do mesmo dia, enquanto
    # o status "ativa" acima impede dois disparos concorrentes.
    versao_execucao = campanha.encerrada_em.isoformat() if campanha.encerrada_em else datetime.now(UTC).date().isoformat()

    # Auditoria A06: o job era enfileirado ANTES de gravar o status; o worker podia pegá-lo enquanto a
    # campanha ainda estava "pausada"/"concluida", ou o commit falhar com o job já na fila. Grava
    # primeiro, enfileira depois; se enfileirar falhar, o status anterior é restaurado.
    status_anterior, encerrada_anterior = campanha.status, campanha.encerrada_em
    campanha.status = "ativa"
    campanha.encerrada_em = None
    await session.commit()
    try:
        job = await enfileirar(
            "prospeccao.coletar_campanha",
            {"campanha_id": campanha.id, "organizacao_id": usuario.organizacao_id},
            idempotency_key=f"{campanha.id}:{versao_execucao}",
        )
    except Exception:
        campanha.status = status_anterior
        campanha.encerrada_em = encerrada_anterior
        await session.commit()
        raise
    _auditar(session, request, usuario, "coletar_campanha_prospeccao", f"campanha:{campanha.id}", {"job_id": job.get("id")})
    await session.commit()
    return {"job_id": job.get("id"), "duplicado": job.get("duplicado", False)}


# --- Fase 3 do Radar de Prospecção (03/09/2026) -- enriquecimento ----------
#
# Fonte escolhida pelo usuário: só verificar se o site do prospect responde,
# sem provedor pago (ver app/verificacao_site.py). Cache de JANELA_CACHE_HORAS
# evita reverificar o mesmo site em sequência.

PROVEDOR_VERIFICACAO_SITE = "verificacao_site"
JANELA_CACHE_ENRIQUECIMENTO_HORAS = 24


@router.post("/{prospect_id}/enriquecer", status_code=status.HTTP_202_ACCEPTED)
async def enriquecer_prospect(
    prospect_id: int, request: Request, session: SessionDep, usuario: ProspeccaoManageDep
) -> dict:
    prospect = await _buscar_prospect(session, prospect_id, usuario.organizacao_id)
    recente = (
        await session.execute(
            select(ProspectEnriquecimento)
            .where(
                ProspectEnriquecimento.prospect_id == prospect.id,
                ProspectEnriquecimento.provedor == PROVEDOR_VERIFICACAO_SITE,
                ProspectEnriquecimento.criado_em >= datetime.now(UTC) - timedelta(hours=JANELA_CACHE_ENRIQUECIMENTO_HORAS),
            )
            .order_by(ProspectEnriquecimento.criado_em.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if recente is not None:
        return {"cache": True, "resultado": recente.payload}

    job = await enfileirar(
        "prospeccao.enriquecer_prospect",
        {"prospect_id": prospect.id, "organizacao_id": usuario.organizacao_id},
        idempotency_key=f"{prospect.id}:{PROVEDOR_VERIFICACAO_SITE}:{datetime.now(UTC).date().isoformat()}",
    )
    _auditar(session, request, usuario, "enriquecer_prospect", f"prospect:{prospect.id}", {"job_id": job.get("id")})
    await session.commit()
    return {"job_id": job.get("id"), "cache": False}


# --- Fase 4 do Radar de Prospecção (03/09/2026) -- triagem de marca --------
#
# SOMENTE indicativa (ver app/prospeccao_triagem.py e DISCLAIMER_TRIAGEM) --
# nunca afirma que uma marca está disponível para registro.


@router.post("/{prospect_id}/triar-marca", status_code=status.HTTP_202_ACCEPTED)
async def triar_marca_prospect_endpoint(
    prospect_id: int, request: Request, session: SessionDep, usuario: ProspeccaoManageDep
) -> dict:
    prospect = await _buscar_prospect(session, prospect_id, usuario.organizacao_id)
    job = await enfileirar(
        "prospeccao.triar_marca_prospect",
        {"prospect_id": prospect.id, "organizacao_id": usuario.organizacao_id},
        idempotency_key=f"{prospect.id}:triagem_marca:{datetime.now(UTC).date().isoformat()}",
    )
    _auditar(session, request, usuario, "triar_marca_prospect", f"prospect:{prospect.id}", {"job_id": job.get("id")})
    await session.commit()
    return {"job_id": job.get("id"), "duplicado": job.get("duplicado", False)}


@router.get("/{prospect_id}/triagens")
async def listar_triagens_prospect(prospect_id: int, session: SessionDep, usuario: ProspeccaoViewDep) -> dict:
    await _buscar_prospect(session, prospect_id, usuario.organizacao_id)
    triagens = (
        (
            await session.execute(
                select(ProspectTriagem)
                .where(
                    ProspectTriagem.organizacao_id == usuario.organizacao_id,
                    ProspectTriagem.prospect_id == prospect_id,
                )
                .order_by(ProspectTriagem.criado_em.desc())
            )
        )
        .scalars()
        .all()
    )
    return {
        "disclaimer": DISCLAIMER_TRIAGEM,
        "itens": [
            {
                "id": item.id,
                "marca_pesquisada": item.marca_pesquisada,
                "classificacao": item.classificacao,
                "justificativa": item.justificativa,
                "total_resultados": item.total_resultados,
                "criado_em": item.criado_em,
            }
            for item in triagens
        ],
    }


# --- Fase 5 do Radar de Prospecção (03/09/2026) -- score e aprovação -------


@router.post("/{prospect_id}/calcular-score", status_code=status.HTTP_202_ACCEPTED)
async def calcular_score_prospect_endpoint(
    prospect_id: int, request: Request, session: SessionDep, usuario: ProspeccaoManageDep
) -> dict:
    prospect = await _buscar_prospect(session, prospect_id, usuario.organizacao_id)
    job = await enfileirar(
        "prospeccao.calcular_score",
        {"prospect_id": prospect.id, "organizacao_id": usuario.organizacao_id},
        idempotency_key=f"{prospect.id}:score:{datetime.now(UTC).date().isoformat()}",
    )
    _auditar(session, request, usuario, "calcular_score_prospect", f"prospect:{prospect.id}", {"job_id": job.get("id")})
    await session.commit()
    return {"job_id": job.get("id"), "duplicado": job.get("duplicado", False)}


@router.post("/{prospect_id}/aprovar", response_model=ProspectResponse)
async def aprovar_prospect(
    prospect_id: int, request: Request, session: SessionDep, usuario: ProspeccaoManageDep
) -> ProspectResponse:
    prospect = await _buscar_prospect(session, prospect_id, usuario.organizacao_id)
    if prospect.status != StatusProspect.NOVO.value:
        raise HTTPException(422, f"Prospect já foi processado (status atual: {prospect.status}).")
    prospect.status = StatusProspect.APROVADO.value
    session.add(
        HistoricoStatusProspect(
            organizacao_id=usuario.organizacao_id,
            prospect_id=prospect.id,
            status=StatusProspect.APROVADO.value,
            por=usuario.nome or "sistema",
        )
    )
    _auditar(session, request, usuario, "aprovar_prospect", f"prospect:{prospect.id}", {})
    await session.commit()
    await session.refresh(prospect)
    return _prospect_response(prospect)


async def obter_politica_prospeccao(session: AsyncSession, organizacao_id: int) -> PoliticaProspeccao:
    politica = (
        await session.execute(select(PoliticaProspeccao).where(PoliticaProspeccao.organizacao_id == organizacao_id))
    ).scalar_one_or_none()
    return politica or PoliticaProspeccao(organizacao_id=organizacao_id, aprovacao_automatica_ativa=False)


@router_campanhas.get("/politica", response_model=PoliticaProspeccaoResponse)
async def consultar_politica_prospeccao(
    session: SessionDep, usuario: ProspeccaoViewDep
) -> PoliticaProspeccaoResponse:
    politica = await obter_politica_prospeccao(session, usuario.organizacao_id)
    return PoliticaProspeccaoResponse(
        aprovacao_automatica_ativa=politica.aprovacao_automatica_ativa,
        score_minimo_aprovacao=politica.score_minimo_aprovacao,
        atualizado_por=politica.atualizado_por,
        atualizado_em=politica.atualizado_em or datetime.now(UTC),
    )


@router_campanhas.put("/politica", response_model=PoliticaProspeccaoResponse)
async def editar_politica_prospeccao(
    dados: PoliticaProspeccaoUpdate, session: SessionDep, usuario: ProspeccaoManageDep
) -> PoliticaProspeccaoResponse:
    politica = (
        await session.execute(
            select(PoliticaProspeccao).where(PoliticaProspeccao.organizacao_id == usuario.organizacao_id)
        )
    ).scalar_one_or_none()
    if politica is None:
        politica = PoliticaProspeccao(organizacao_id=usuario.organizacao_id)
        session.add(politica)
    politica.aprovacao_automatica_ativa = dados.aprovacao_automatica_ativa
    politica.score_minimo_aprovacao = dados.score_minimo_aprovacao
    politica.atualizado_por = usuario.ator
    await session.commit()
    await session.refresh(politica)
    return PoliticaProspeccaoResponse(
        aprovacao_automatica_ativa=politica.aprovacao_automatica_ativa,
        score_minimo_aprovacao=politica.score_minimo_aprovacao,
        atualizado_por=politica.atualizado_por,
        atualizado_em=politica.atualizado_em,
    )


@router_campanhas.get("/dashboard")
async def dashboard_prospeccao(
    session: SessionDep, usuario: ProspeccaoViewDep, dias: Annotated[int, Query(ge=7, le=180)] = 30
) -> dict:
    org = usuario.organizacao_id
    funil = dict(
        (
            await session.execute(
                select(Prospect.status, func.count()).where(Prospect.organizacao_id == org).group_by(Prospect.status)
            )
        ).all()
    )

    desde = datetime.now(UTC) - timedelta(days=dias)
    # Achado D1 da auditoria de 06/09/2026 (mesmo padrao de app.api.juridico,
    # achado JUR-1): trunca no fuso de Brasilia, nao no fuso da sessao (UTC).
    data_prospect_brasil = func.date(func.timezone("America/Sao_Paulo", Prospect.criado_em))
    criados_por_dia = dict(
        (
            await session.execute(
                select(data_prospect_brasil, func.count())
                .where(Prospect.organizacao_id == org, Prospect.criado_em >= desde)
                .group_by(data_prospect_brasil)
            )
        ).all()
    )
    hoje = datetime.now(UTC).astimezone(FUSO_BRASIL).date()
    serie = [
        {"data": (hoje - timedelta(days=offset)).isoformat(), "prospects_criados": int(criados_por_dia.get(hoje - timedelta(days=offset), 0))}
        for offset in range(dias, -1, -1)
    ]

    return {"funil": funil, "dias": dias, "serie": serie}


# --- Importação do cache nacional de empresas (Dados Abertos do CNPJ) ------
#
# Restrito a superadmin: alimenta cache_estabelecimentos_rfb, que não é por
# tenant -- afeta a plataforma inteira, não uma organização só. Roda pelo
# worker (não preso à sessão HTTP/SSH de quem disparou -- uma importação
# rodando via SSH direto já morreu no meio do download em 03/09/2026 quando
# a conexão caiu).




@router_campanhas.post(
    "/importar-cnpj-rfb", status_code=status.HTTP_202_ACCEPTED, response_model=ImportacaoCnpjRfbResponse
)
async def disparar_importacao_cnpj_rfb(
    dados: ImportacaoCnpjRfbTrigger, request: Request, session: SessionDep, usuario: SuperAdminDep
) -> ImportacaoCnpjRfbResponse:
    em_andamento = (
        await session.execute(select(ImportacaoCnpjRfb).where(ImportacaoCnpjRfb.status == "executando").limit(1))
    ).scalar_one_or_none()
    if em_andamento is not None and _importacao_abandonada(em_andamento):
        # Sem nenhuma etapa gravada 1h depois do disparo, o worker nunca
        # assumiu a execução (ex.: a corrida do enfileiramento abaixo) --
        # libera o botão em vez de bloquear para sempre.
        em_andamento.status = "erro"
        em_andamento.erro = "Importação abandonada: nenhum progresso registrado pelo worker."
        em_andamento.concluido_em = datetime.now(UTC)
        # Zera o token para cercar o worker antigo (revisão do Codex, PR #172).
        em_andamento.worker_token = None
        await session.flush()
    elif em_andamento is not None:
        raise HTTPException(422, "Já existe uma importação em andamento -- aguarde terminar antes de disparar outra.")

    execucao = ImportacaoCnpjRfb(
        status="executando",
        periodo=dados.periodo,
        solicitado_por=usuario.nome or "sistema",
        total_processados=0,
        total_validos=0,
        solicitado_em=datetime.now(UTC),
    )
    session.add(execucao)
    await session.flush()
    _auditar(session, request, usuario, "importar_cnpj_rfb", f"importacao_cnpj_rfb:{execucao.id}", {})
    # Achado (30/09/2026): o job era enfileirado ANTES do commit -- o worker
    # pegava na hora, não achava a execução e seguia sem gravar progresso nem
    # a conclusão, deixando a tela eternamente "Em andamento" com 0%. Grava
    # primeiro, enfileira depois; se enfileirar falhar, a execução vira erro.
    await session.commit()
    try:
        await enfileirar(
            "prospeccao.importar_cnpj_rfb",
            {"execucao_id": execucao.id, "periodo": dados.periodo, "limite_linhas": dados.limite_linhas},
        )
    except Exception:
        execucao.status = "erro"
        execucao.erro = "Não foi possível colocar a importação na fila do worker."
        execucao.concluido_em = datetime.now(UTC)
        await session.commit()
        raise
    await session.refresh(execucao)
    return ImportacaoCnpjRfbResponse.model_validate(execucao)


@router_campanhas.post("/importar-cnpj-rfb/{execucao_id}/parar", response_model=ImportacaoCnpjRfbResponse)
async def parar_importacao_cnpj_rfb(
    execucao_id: int, request: Request, session: SessionDep, usuario: SuperAdminDep
) -> ImportacaoCnpjRfbResponse:
    """Pedido do usuário (30/09/2026): não havia como interromper a
    importação pela tela. Marca a execução como "cancelado"; o worker confere
    esse status a cada arquivo concluído e encerra sem retry. Libera o botão
    de disparo na hora."""
    execucao = await session.get(ImportacaoCnpjRfb, execucao_id)
    if execucao is None:
        raise HTTPException(404, "Importação não encontrada.")
    if execucao.status != "executando":
        raise HTTPException(422, "Esta importação não está em andamento.")
    execucao.status = "cancelado"
    execucao.erro = f"Interrompida por {usuario.nome or 'administrador'}."
    execucao.concluido_em = datetime.now(UTC)
    _auditar(session, request, usuario, "parar_importacao_cnpj_rfb", f"importacao_cnpj_rfb:{execucao.id}", {})
    await session.commit()
    await session.refresh(execucao)
    return ImportacaoCnpjRfbResponse.model_validate(execucao)


@router_campanhas.get("/importar-cnpj-rfb", response_model=list[ImportacaoCnpjRfbResponse])
async def listar_importacoes_cnpj_rfb(
    session: SessionDep, usuario: SuperAdminDep, limite: Annotated[int, Query(ge=1, le=50)] = 10
) -> list[ImportacaoCnpjRfbResponse]:
    # Achado 16.2 da auditoria fina do Radar de Prospecção (24/09/2026): só o
    # disparo (POST) era restrito a superadmin -- a listagem usava
    # ProspeccaoViewDep, vazando pra qualquer organização com prospeccao.view
    # informação operacional de plataforma (quem disparou a importação em
    # outra organização, período, volume processado, erro). ImportacaoCnpjRfb
    # não tem organizacao_id -- é global, não por tenant.
    execucoes = (
        (
            await session.execute(
                select(ImportacaoCnpjRfb).order_by(ImportacaoCnpjRfb.solicitado_em.desc()).limit(limite)
            )
        )
        .scalars()
        .all()
    )
    return [ImportacaoCnpjRfbResponse.model_validate(item) for item in execucoes]


# --- Fase 5 do Radar de Prospecção (04/09/2026) -- opt-out de prospecção ---
#
# Achado FASE5-5 da auditoria (04/09/2026): não existia nenhum mecanismo para
# alguém pedir pra não ser mais contatado por prospecção comercial (só Lead
# tinha isso, via app/api/privacidade.py). Quem entra aqui nunca mais vira
# Prospect nessa organização (checado em _esta_suprimido, chamado por
# _criar_prospect -- único ponto de criação, usado por criar_prospect,
# importar_prospects e o job prospeccao.coletar_campanha). Prospects já
# existentes que casarem são rejeitados e têm os dados de contato apagados
# na hora, igual à anonimização de Lead.


def _anonimizar_prospect(prospect: Prospect) -> None:
    prospect.telefone = None
    prospect.email = None
    prospect.site = None


@router_campanhas.post(
    "/supressoes", status_code=status.HTTP_201_CREATED, response_model=SupressaoProspeccaoResponse
)
async def criar_supressao_prospeccao(
    dados: SupressaoProspeccaoCreate, request: Request, session: SessionDep, usuario: ProspeccaoManageDep
) -> SupressaoProspeccaoResponse:
    supressao = SupressaoProspeccao(
        organizacao_id=usuario.organizacao_id,
        cnpj=dados.cnpj,
        email=dados.email,
        motivo=dados.motivo,
        criado_por=usuario.nome or "sistema",
    )
    session.add(supressao)
    await session.flush()

    condicoes = []
    if dados.cnpj:
        condicoes.append(Prospect.cnpj == dados.cnpj)
    if dados.email:
        condicoes.append(func.lower(Prospect.email) == dados.email)
    afetados = 0
    if condicoes:
        prospects = (
            (
                await session.execute(
                    select(Prospect).where(Prospect.organizacao_id == usuario.organizacao_id, or_(*condicoes))
                )
            )
            .scalars()
            .all()
        )
        for prospect in prospects:
            if prospect.status not in (StatusProspect.CONVERTIDO_LEAD.value,):
                prospect.status = StatusProspect.REJEITADO.value
                prospect.motivo_descarte = "opt_out_lgpd"
            _anonimizar_prospect(prospect)
            session.add(
                HistoricoStatusProspect(
                    organizacao_id=usuario.organizacao_id,
                    prospect_id=prospect.id,
                    status=prospect.status,
                    por=f"opt_out:{usuario.nome or 'sistema'}",
                )
            )
            afetados += 1

    _auditar(
        session,
        request,
        usuario,
        "criar_supressao",
        f"supressao_prospeccao:{supressao.id}",
        {"prospects_afetados": afetados},
    )
    await session.commit()
    await session.refresh(supressao)
    return SupressaoProspeccaoResponse.model_validate(supressao)


@router_campanhas.get("/supressoes", response_model=SupressaoProspeccaoListResponse)
async def listar_supressoes_prospeccao(
    session: SessionDep,
    usuario: ProspeccaoViewDep,
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
    deslocamento: Annotated[int, Query(ge=0)] = 0,
) -> SupressaoProspeccaoListResponse:
    total = (
        await session.execute(
            select(func.count())
            .select_from(SupressaoProspeccao)
            .where(SupressaoProspeccao.organizacao_id == usuario.organizacao_id)
        )
    ).scalar_one()
    itens = (
        (
            await session.execute(
                select(SupressaoProspeccao)
                .where(SupressaoProspeccao.organizacao_id == usuario.organizacao_id)
                .order_by(SupressaoProspeccao.criado_em.desc())
                .limit(limite)
                .offset(deslocamento)
            )
        )
        .scalars()
        .all()
    )
    return SupressaoProspeccaoListResponse(
        total=total,
        limite=limite,
        deslocamento=deslocamento,
        itens=[SupressaoProspeccaoResponse.model_validate(item) for item in itens],
    )


@router_campanhas.delete("/supressoes/{supressao_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remover_supressao_prospeccao(
    supressao_id: int, request: Request, session: SessionDep, usuario: ProspeccaoManageDep
) -> None:
    supressao = (
        await session.execute(
            select(SupressaoProspeccao).where(
                SupressaoProspeccao.id == supressao_id, SupressaoProspeccao.organizacao_id == usuario.organizacao_id
            )
        )
    ).scalar_one_or_none()
    if supressao is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Supressão não encontrada")
    await session.delete(supressao)
    _auditar(session, request, usuario, "remover_supressao", f"supressao_prospeccao:{supressao_id}", {})
    await session.commit()
