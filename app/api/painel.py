"""Painel executivo e central de notificações da tela de visão geral.

Consolida, em uma única tela, os indicadores que hoje estão espalhados pelas
rotinas (financeiro, jurídico, risco, comercial, aprendizado) e reúne as
notificações pendentes do sistema. Cada bloco respeita a permissão do módulo:
o CEO — que tem todas — vê tudo; um operador vê apenas o que lhe cabe.
"""

from datetime import UTC, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, case, cast, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.juridico import FUSO_BRASIL, STATUS_ATIVOS
from app.auditing import criar_evento_auditoria
from app.auth import UsuarioAutenticado, exigir_permissao
from app.database import get_session
from app.datas import hoje_brasil
from app.models import (
    AlertaSistema,
    AvaliacaoRiscoMarca,
    LancamentoFinanceiro,
    Lead,
    MensagemClientePortal,
    ModeloRegistrabilidade,
    NotificacaoJuridica,
    ParcelaFinanceira,
    PesquisaMarca,
    PrazoJuridico,
    PropostaComercial,
    StatusLead,
)
from app.trademarks.model_status import StatusModelo

router = APIRouter(prefix="/v1/admin", tags=["painel executivo"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]
DashboardDep = Annotated[UsuarioAutenticado, Depends(exigir_permissao("dashboard.view"))]

# Alerta do sistema (código) -> tela onde o CEO resolve a pendência.
_DESTINO_ALERTA = {
    "RETENCAO_PENDENTE": "/admin/confiabilidade",
    "TRIAL_EXPIRADO": "/admin/saas",
    "PREVISOES_REPROCESSADAS": "/admin/aprendizado",
    "AGENTES_REPROCESSADOS": "/admin/aprendizado",
    "MODELO_APRENDIZADO_ATIVADO": "/admin/aprendizado",
    "MODELO_APRENDIZADO_AGUARDANDO_REVISOES": "/admin/aprendizado",
    "MODELO_APRENDIZADO_BLOQUEADO": "/admin/aprendizado",
    # Compatibilidade com alertas persistidos antes da nomenclatura formal da Fase 5.
    "MODELO_APRENDIZADO_REPROVADO": "/admin/aprendizado",
    "NOVA_PESQUISA": "/admin/pesquisas",
}
# Códigos de alerta visíveis à equipe comercial (leads.view), não apenas a quem tem
# production.manage — para não misturar ruído de produção na central de quem atende.
# Achado P1 da auditoria de Leads (03/09/2026): só NOVA_PESQUISA chegava a
# quem tinha apenas leads.view (sem production.manage) -- os alertas que o
# worker gera para automações de Leads/CRM (cadência, reengajamento,
# retenção de dados) ficavam invisíveis para esse perfil.
_CODIGOS_ALERTA_COMERCIAL = frozenset(
    {
        "NOVA_PESQUISA",
        "RETENCAO_PENDENTE",
        "REENGAJAMENTO_CRM_EXECUTADO",
        "CADENCIA_EMAILS_PROCESSADOS",
        "CADENCIA_PAUSADA_POR_RESPOSTA",
    }
)
_SEVERIDADES_ACIONAVEIS = frozenset({"aviso", "alerta", "critico", "critica"})
_PREFIXO_AVISO_CRITICO_PENDENTE = "AVISO_CRITICO_PENDENTE_"


async def _bloco_financeiro(session: AsyncSession, organizacao_id: int) -> dict:
    hoje = hoje_brasil()
    restante = ParcelaFinanceira.valor - func.coalesce(ParcelaFinanceira.valor_pago, 0)
    em_aberto = ParcelaFinanceira.status != "paga"
    linha = (
        await session.execute(
            select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                and_(em_aberto, LancamentoFinanceiro.tipo == "receber"),
                                restante,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (and_(em_aberto, LancamentoFinanceiro.tipo == "pagar"), restante),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                and_(em_aberto, ParcelaFinanceira.vencimento < hoje),
                                restante,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.count().filter(and_(em_aberto, ParcelaFinanceira.vencimento < hoje)),
            )
            .select_from(ParcelaFinanceira)
            .join(
                LancamentoFinanceiro,
                LancamentoFinanceiro.id == ParcelaFinanceira.lancamento_id,
            )
            .where(
                ParcelaFinanceira.organizacao_id == organizacao_id,
                LancamentoFinanceiro.status != "cancelado",
            )
        )
    ).one()
    return {
        "receber_aberto": float(linha[0]),
        "pagar_aberto": float(linha[1]),
        "vencido": float(linha[2]),
        "parcelas_vencidas": int(linha[3]),
        "url": "/admin/financeiro",
    }


async def _bloco_juridico(session: AsyncSession, organizacao_id: int) -> dict:
    # Achado D1 da auditoria de 06/09/2026: "vence_hoje"/"proximos_7_dias" usavam
    # func.date(vencimento_em) == hoje, truncando o timestamptz no timezone da
    # sessao Postgres (UTC) em vez do calendario civil de Brasilia -- mesma
    # classe de bug ja corrigida em app.api.juridico (achado JUR-1, 04/09/2026),
    # mas essa correcao nunca chegou a esta copia duplicada da logica. Segue
    # aqui o mesmo padrao ja comprovado la: compara o timestamptz contra
    # limites absolutos (UTC) calculados a partir do dia civil de Brasilia, em
    # vez de truncar a coluna dentro do SQL.
    ativo = PrazoJuridico.status.in_(STATUS_ATIVOS)
    agora = datetime.now(UTC)
    hoje_brasil = agora.astimezone(FUSO_BRASIL).date()
    hoje_inicio = datetime.combine(hoje_brasil, time.min, FUSO_BRASIL).astimezone(UTC)
    hoje_fim = datetime.combine(hoje_brasil, time.max, FUSO_BRASIL).astimezone(UTC)
    sete_dias_fim = datetime.combine(hoje_brasil + timedelta(days=7), time.max, FUSO_BRASIL).astimezone(UTC)
    linha = (
        await session.execute(
            select(
                func.count().filter(and_(ativo, PrazoJuridico.vencimento_em < hoje_inicio)),
                func.count().filter(
                    and_(ativo, PrazoJuridico.vencimento_em >= hoje_inicio, PrazoJuridico.vencimento_em <= hoje_fim)
                ),
                func.count().filter(
                    and_(ativo, PrazoJuridico.vencimento_em > hoje_fim, PrazoJuridico.vencimento_em <= sete_dias_fim)
                ),
                func.count().filter(and_(ativo, PrazoJuridico.confirmado.is_(False))),
            ).where(PrazoJuridico.organizacao_id == organizacao_id)
        )
    ).one()
    return {
        "vencidos": int(linha[0]),
        "vence_hoje": int(linha[1]),
        "proximos_7_dias": int(linha[2]),
        "aguardando_confirmacao": int(linha[3]),
        "url": "/admin/operacao-juridica",
    }


async def _bloco_comercial(session: AsyncSession, organizacao_id: int) -> dict:
    linha = (
        await session.execute(
            select(
                select(func.count()).select_from(Lead).where(Lead.organizacao_id == organizacao_id).scalar_subquery(),
                select(func.count())
                .select_from(Lead)
                .where(Lead.organizacao_id == organizacao_id, Lead.status == StatusLead.NOVO)
                .scalar_subquery(),
                select(func.count())
                .select_from(PesquisaMarca)
                .where(PesquisaMarca.organizacao_id == organizacao_id)
                .scalar_subquery(),
            )
        )
    ).one()
    return {
        "leads_total": int(linha[0]),
        "leads_novos": int(linha[1]),
        "pesquisas_total": int(linha[2]),
        "url": "/admin/pesquisas",
    }


async def _bloco_risco(session: AsyncSession, organizacao_id: int) -> dict:
    linha = (
        await session.execute(
            select(
                func.count().filter(AvaliacaoRiscoMarca.nivel.in_(["alto", "critico"])),
                func.count().filter(AvaliacaoRiscoMarca.nivel_humano.is_(None)),
            )
            .select_from(AvaliacaoRiscoMarca)
            .join(PesquisaMarca, PesquisaMarca.id == AvaliacaoRiscoMarca.pesquisa_id)
            .where(PesquisaMarca.organizacao_id == organizacao_id)
        )
    ).one()
    return {
        "elevados": int(linha[0]),
        "pendentes_revisao": int(linha[1]),
        "url": "/admin/pesquisas",
    }


async def _bloco_aprendizado(session: AsyncSession) -> dict:
    modelo = (
        await session.execute(
            select(ModeloRegistrabilidade)
            .where(ModeloRegistrabilidade.status == StatusModelo.ACTIVE.value)
            .order_by(ModeloRegistrabilidade.treinado_em.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return {
        "modelo_ativo": modelo is not None,
        "versao": modelo.versao if modelo else None,
        "url": "/admin/aprendizado",
    }


@router.get("/painel-executivo")
async def painel_executivo(session: SessionDep, usuario: DashboardDep) -> dict:
    """Resumo cruzado das rotinas para a visão geral (cards por módulo permitido)."""
    organizacao_id = getattr(usuario, "organizacao_id", 1)
    painel: dict = {"comercial": await _bloco_comercial(session, organizacao_id)}
    if usuario.pode("finance.view"):
        painel["financeiro"] = await _bloco_financeiro(session, organizacao_id)
    if usuario.pode("legal.view"):
        painel["juridico"] = await _bloco_juridico(session, organizacao_id)
    if usuario.pode("risk.view"):
        painel["risco"] = await _bloco_risco(session, organizacao_id)
    if usuario.pode("learning.view"):
        painel["aprendizado"] = await _bloco_aprendizado(session)
    return painel


def _media_horas(intervalos: list[tuple[datetime | None, datetime | None]]) -> float | None:
    """Calcula tempos operacionais sem deixar registros inconsistentes distorcerem o KPI."""
    valores = [
        (fim - inicio).total_seconds() / 3600
        for inicio, fim in intervalos
        if inicio is not None and fim is not None and fim >= inicio
    ]
    return round(sum(valores) / len(valores), 1) if valores else None


@router.get("/indicadores-fluxo")
async def indicadores_fluxo(
    session: SessionDep,
    usuario: DashboardDep,
    dias: int = Query(default=90, ge=7, le=365),
) -> dict:
    """Conversão e tempo da jornada aceita → paga → jurídico → protocolo.

    O período é definido pelo aceite, evento que inicia a contratação. Assim,
    todas as taxas usam a mesma coorte e não misturam propostas antigas no
    denominador. Valores financeiros e etapas jurídicas continuam protegidos
    pelas permissões dos respectivos módulos.
    """
    agora = datetime.now(UTC)
    desde = agora - timedelta(days=dias)
    propostas = list(
        (
            await session.execute(
                select(PropostaComercial).where(
                    PropostaComercial.organizacao_id == usuario.organizacao_id,
                    PropostaComercial.status == "aceita",
                    PropostaComercial.aceito_em >= desde,
                )
            )
        )
        .scalars()
        .all()
    )

    aceitas = len(propostas)
    pagas = [item for item in propostas if item.pagamento_confirmado_em is not None]
    recebidas = [item for item in pagas if item.juridico_recebido_em is not None]
    protocoladas = [item for item in recebidas if item.protocolo_em is not None]

    pode_financeiro = usuario.pode("finance.view")
    pode_juridico = usuario.pode("legal.view")
    etapas = [{"id": "aceite", "label": "Propostas aceitas", "total": aceitas}]
    if pode_financeiro:
        etapas.append({"id": "pagamento", "label": "Pagamentos confirmados", "total": len(pagas)})
    if pode_juridico:
        etapas.extend(
            [
                {"id": "juridico", "label": "Recebidas pelo jurídico", "total": len(recebidas)},
                {"id": "protocolo", "label": "Protocoladas no INPI", "total": len(protocoladas)},
            ]
        )

    resposta: dict = {
        "periodo_dias": dias,
        "atualizado_em": agora,
        "etapas": etapas,
        "taxas": {},
        "tempos_medios_horas": {},
        "gargalos": {},
    }
    if pode_financeiro:
        resposta["valor_contratado"] = float(
            sum((item.honorarios or 0) + (item.taxa_gru or 0) for item in propostas)
        )
        resposta["taxas"]["aceite_pagamento"] = round(len(pagas) / aceitas, 4) if aceitas else None
        resposta["tempos_medios_horas"]["aceite_pagamento"] = _media_horas(
            [(item.aceito_em, item.pagamento_confirmado_em) for item in pagas]
        )
        resposta["gargalos"]["aguardando_pagamento"] = aceitas - len(pagas)
    if pode_juridico:
        resposta["taxas"]["pagamento_juridico"] = round(len(recebidas) / len(pagas), 4) if pagas else None
        resposta["taxas"]["juridico_protocolo"] = (
            round(len(protocoladas) / len(recebidas), 4) if recebidas else None
        )
        resposta["taxas"]["aceite_protocolo"] = round(len(protocoladas) / aceitas, 4) if aceitas else None
        resposta["tempos_medios_horas"]["pagamento_juridico"] = _media_horas(
            [(item.pagamento_confirmado_em, item.juridico_recebido_em) for item in recebidas]
        )
        resposta["tempos_medios_horas"]["juridico_protocolo"] = _media_horas(
            [(item.juridico_recebido_em, item.protocolo_em) for item in protocoladas]
        )
        resposta["tempos_medios_horas"]["aceite_protocolo"] = _media_horas(
            [(item.aceito_em, item.protocolo_em) for item in protocoladas]
        )
        resposta["gargalos"]["aguardando_juridico"] = len(pagas) - len(recebidas)
        resposta["gargalos"]["aguardando_protocolo"] = len(recebidas) - len(protocoladas)
    return resposta


@router.get("/notificacoes")
async def listar_notificacoes(
    session: SessionDep,
    usuario: DashboardDep,
    todas: bool = False,
    limite: int = 50,
) -> dict:
    """Notificações do sistema, unificando jurídico e alertas gerais.

    Por padrão retorna apenas as pendentes (uso do sino no topo do painel);
    com `todas=true` inclui também as já lidas/resolvidas, para a central
    completa em `/admin/notificacoes`.
    """
    organizacao_id = getattr(usuario, "organizacao_id", 1)
    itens: list[dict] = []

    if usuario.pode("legal.view"):
        filtros = [
            NotificacaoJuridica.organizacao_id == organizacao_id,
            NotificacaoJuridica.status != "arquivada",
            or_(
                NotificacaoJuridica.destinatario_id.is_(None),
                NotificacaoJuridica.destinatario_id == usuario.id,
            ),
        ]
        if not todas:
            filtros.append(NotificacaoJuridica.lida_em.is_(None))
        juridicas = (
            (
                await session.execute(
                    select(NotificacaoJuridica)
                    .where(*filtros)
                    .order_by(NotificacaoJuridica.criado_em.desc())
                    .limit(limite)
                )
            )
            .scalars()
            .all()
        )
        for item in juridicas:
            itens.append(
                {
                    "id": item.id,
                    "fonte": "juridico",
                    "severidade": "aviso" if item.tipo in {"vencido", "escalonado"} else "info",
                    "titulo": item.titulo,
                    "mensagem": item.mensagem,
                    "criado_em": item.criado_em,
                    "lida": item.lida_em is not None,
                    "url": "/admin/operacao-juridica",
                }
            )

    escopo_alertas = _escopo_alertas_sistema(usuario)
    if escopo_alertas is not None:
        filtros_sistema = [escopo_alertas]
        if not todas:
            filtros_sistema.extend(
                [AlertaSistema.resolvido_em.is_(None), ~_alerta_lido_no_banco(usuario.id)]
            )
        alertas = (
            (
                await session.execute(
                    select(AlertaSistema)
                    .where(*filtros_sistema)
                    .order_by(AlertaSistema.criado_em.desc(), AlertaSistema.id.desc())
                    .limit(limite)
                )
            )
            .scalars()
            .all()
        )
        itens.extend(_serializar_alerta_sistema(item, usuario) for item in alertas)

    # Achado do usuário (21/09/2026): mensagem do cliente pelo portal não
    # gerava nenhum aviso pra equipe além do selo "!" na lista de Leads
    # (admin-leads.js) -- aqui vira uma fonte a mais da central, derivada
    # direto de MensagemClientePortal.lida_em (já mantido por
    # marcar_mensagens_portal_lidas, app/api/portal_cliente.py) em vez de
    # duplicar estado numa tabela nova. Uma notificação por lead, não por
    # mensagem, batendo com o pedido ("notificação no lead").
    if usuario.pode("leads.view"):
        filtros_mensagens = [
            Lead.organizacao_id == organizacao_id,
            MensagemClientePortal.autor_tipo == "cliente",
        ]
        if usuario.perfil != "administrador" and not usuario.superadmin:
            filtros_mensagens.append(Lead.responsavel_id == usuario.id)
        pendentes_count = func.count(MensagemClientePortal.id).filter(MensagemClientePortal.lida_em.is_(None))
        ultima_mensagem = func.max(MensagemClientePortal.criado_em)
        consulta_mensagens = (
            select(Lead.id, Lead.nome, Lead.marca, pendentes_count, ultima_mensagem)
            .join(MensagemClientePortal, MensagemClientePortal.lead_id == Lead.id)
            .where(*filtros_mensagens)
            .group_by(Lead.id, Lead.nome, Lead.marca)
        )
        if not todas:
            # Achado do Codex review (PR #91): filtrar "sem pendência" em
            # Python DEPOIS do LIMIT deixava leads com mensagem não lida de
            # fora sempre que havia mais de `limite` leads com histórico de
            # mensagem -- o sino podia dizer "Tudo em dia" com pendência
            # real. Filtra no SQL (HAVING) antes do LIMIT.
            consulta_mensagens = consulta_mensagens.having(pendentes_count > 0)
        linhas_mensagens = await session.execute(consulta_mensagens.order_by(ultima_mensagem.desc()).limit(limite))
        for lead_id, nome, marca, pendentes_lead, ultima_em in linhas_mensagens.all():
            itens.append(
                {
                    "id": lead_id,
                    "fonte": "mensagem_portal",
                    "severidade": "info",
                    "titulo": f"Mensagem de {nome}",
                    "mensagem": (
                        f"{pendentes_lead} {'mensagens' if pendentes_lead != 1 else 'mensagem'} não lida(s)"
                        f" sobre {marca or 'contato geral'}"
                        if pendentes_lead
                        else f"Sem mensagens pendentes de {nome}"
                    ),
                    "criado_em": ultima_em,
                    "lida": pendentes_lead == 0,
                    "url": f"/admin/pesquisas?lead_id={lead_id}",
                }
            )

    itens.sort(key=lambda x: x["criado_em"] or datetime.min.replace(tzinfo=UTC), reverse=True)
    pendentes = sum(1 for item in itens if not item["lida"])
    return {"total": pendentes, "total_itens": len(itens), "itens": itens}


# Alertas da organização e da plataforma são compartilhados. Leitura e
# resolução são estados diferentes: a primeira só afeta o usuário atual.
def _lido_pelo_usuario(alerta: AlertaSistema, usuario_id: int) -> bool:
    return usuario_id in ((alerta.detalhes or {}).get("lido_por") or [])


def _alerta_lido_no_banco(usuario_id: int):
    # A coluna é JSON. A contenção JSONB usa a mesma identidade numérica
    # gravada em detalhes["lido_por"] e não confunde, por exemplo, 1 com 10.
    return func.coalesce(cast(AlertaSistema.detalhes, JSONB).contains({"lido_por": [usuario_id]}), False)


def _marcar_lido_pelo_usuario(alerta: AlertaSistema, usuario_id: int, lido: bool) -> None:
    detalhes = dict(alerta.detalhes or {})
    lido_por = [item for item in (detalhes.get("lido_por") or []) if item != usuario_id]
    if lido:
        lido_por.append(usuario_id)
    detalhes["lido_por"] = lido_por
    # Nova instância do dict: a coluna JSON não rastreia mutação interna.
    alerta.detalhes = detalhes


def _escopo_alertas_sistema(usuario: UsuarioAutenticado):
    """Mantém a visibilidade do sino para leitura, central e ações."""
    da_organizacao = AlertaSistema.organizacao_id == usuario.organizacao_id
    comercial = AlertaSistema.codigo.in_(_CODIGOS_ALERTA_COMERCIAL)
    pode_producao = usuario.pode_no_plano("production.manage")
    pode_comercial = usuario.pode_no_plano("leads.view")
    if pode_producao:
        if not pode_comercial:
            da_organizacao = and_(da_organizacao, ~comercial)
        return or_(da_organizacao, AlertaSistema.organizacao_id.is_(None))
    if pode_comercial:
        return and_(da_organizacao, comercial)
    return None


def _pode_resolver_alerta(usuario: UsuarioAutenticado, alerta: AlertaSistema) -> bool:
    # O lembrete só encerra após as confirmações obrigatórias no fluxo de avisos.
    if alerta.codigo.startswith(_PREFIXO_AVISO_CRITICO_PENDENTE):
        return False
    return alerta.organizacao_id == usuario.organizacao_id and (
        usuario.pode_no_plano("production.manage")
        or (alerta.codigo in _CODIGOS_ALERTA_COMERCIAL and usuario.pode_no_plano("leads.manage"))
    )


def _serializar_alerta_sistema(alerta: AlertaSistema, usuario: UsuarioAutenticado) -> dict:
    resolvida = alerta.resolvido_em is not None
    return {
        "id": alerta.id,
        "fonte": "sistema",
        "severidade": alerta.severidade,
        "titulo": alerta.codigo.replace("_", " ").capitalize(),
        "mensagem": alerta.mensagem,
        "criado_em": alerta.criado_em,
        "lida": resolvida or _lido_pelo_usuario(alerta, usuario.id),
        "resolvida": resolvida,
        "pode_alterar_leitura": not resolvida,
        "pode_resolver": not resolvida and _pode_resolver_alerta(usuario, alerta),
        "url": _DESTINO_ALERTA.get(alerta.codigo, "/admin/producao"),
    }


async def _alerta_com_bloqueio(
    session: AsyncSession, usuario: UsuarioAutenticado, item_id: int, *, somente_organizacao: bool = False
) -> AlertaSistema:
    escopo_alertas = _escopo_alertas_sistema(usuario)
    if escopo_alertas is None:
        raise HTTPException(404, "Notificação não encontrada")
    consulta = select(AlertaSistema).where(AlertaSistema.id == item_id, escopo_alertas)
    if somente_organizacao:
        consulta = consulta.where(AlertaSistema.organizacao_id == usuario.organizacao_id)
        if not usuario.pode_no_plano("production.manage"):
            if not usuario.pode_no_plano("leads.manage"):
                raise HTTPException(404, "Notificação não encontrada")
            consulta = consulta.where(AlertaSistema.codigo.in_(_CODIGOS_ALERTA_COMERCIAL))
    # Leitura e resolução usam o mesmo bloqueio da linha. Dois usuários
    # não podem ler-alterar-gravar a lista ao mesmo tempo.
    item = (await session.execute(consulta.with_for_update())).scalar_one_or_none()
    if item is None:
        raise HTTPException(404, "Notificação não encontrada")
    return item


async def _alterar_leitura_alerta(
    session: AsyncSession, usuario: UsuarioAutenticado, item_id: int, *, lida: bool
) -> None:
    item = await _alerta_com_bloqueio(session, usuario, item_id)
    if item.resolvido_em is not None:
        if not lida:
            raise HTTPException(409, "Não é possível marcar um alerta resolvido como não lido.")
        return
    if _lido_pelo_usuario(item, usuario.id) != lida:
        _marcar_lido_pelo_usuario(item, usuario.id, lida)


@router.get("/notificacoes/rotinas")
async def listar_alertas_rotinas(
    session: SessionDep,
    usuario: DashboardDep,
    limite: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict:
    """Conta todas as rotinas acionáveis não lidas, mas limita a lista do sino."""
    escopo_alertas = _escopo_alertas_sistema(usuario)
    if escopo_alertas is None:
        return {"total": 0, "itens": []}
    linhas = (
        await session.execute(
            select(AlertaSistema, func.count().over().label("total"))
            .where(
                escopo_alertas,
                AlertaSistema.resolvido_em.is_(None),
                AlertaSistema.severidade.in_(_SEVERIDADES_ACIONAVEIS),
                ~_alerta_lido_no_banco(usuario.id),
            )
            .order_by(AlertaSistema.criado_em.desc(), AlertaSistema.id.desc())
            .limit(limite)
        )
    ).all()
    # A janela conta no mesmo snapshot do LIMIT, sem carregar todo o histórico.
    return {
        "total": linhas[0][1] if linhas else 0,
        "itens": [_serializar_alerta_sistema(item, usuario) for item, _ in linhas],
    }


@router.post("/notificacoes/sistema/{item_id}/resolver")
async def resolver_notificacao_sistema(item_id: int, session: SessionDep, usuario: DashboardDep) -> dict:
    """Encerra um alerta da organização; leitura pessoal não passa por aqui."""
    item = await _alerta_com_bloqueio(session, usuario, item_id, somente_organizacao=True)
    if not _pode_resolver_alerta(usuario, item):
        raise HTTPException(404, "Notificação não encontrada")
    if item.resolvido_em is None:
        item.resolvido_em = datetime.now(UTC)
        session.add(
            criar_evento_auditoria(
                organizacao_id=usuario.organizacao_id,
                ator=usuario.ator,
                actor_id=usuario.id,
                acao="RESOLVER_ALERTA",
                recurso=f"AlertaSistema:{item_id}",
                sucesso=True,
                status_http=200,
            )
        )
    await session.commit()
    return {"lida": True, "resolvida": True, "pode_alterar_leitura": False, "pode_resolver": False}


@router.post("/notificacoes/{fonte}/{item_id}/lida")
async def marcar_notificacao_lida(fonte: str, item_id: int, session: SessionDep, usuario: DashboardDep) -> dict:
    """Marca uma notificação da central como lida, respeitando a fonte."""
    organizacao_id = getattr(usuario, "organizacao_id", 1)
    agora = datetime.now(UTC)
    if fonte == "juridico" and usuario.pode("legal.view"):
        item = (
            await session.execute(
                select(NotificacaoJuridica).where(
                    NotificacaoJuridica.id == item_id,
                    NotificacaoJuridica.organizacao_id == organizacao_id,
                    or_(
                        NotificacaoJuridica.destinatario_id.is_(None),
                        NotificacaoJuridica.destinatario_id == usuario.id,
                    ),
                )
            )
        ).scalar_one_or_none()
        if item is None:
            raise HTTPException(404, "Notificação não encontrada")
        item.status = "lida"
        item.lida_em = agora
        item.lida_por = usuario.ator
    elif fonte == "sistema":
        await _alterar_leitura_alerta(session, usuario, item_id, lida=True)
    elif fonte == "mensagem_portal" and usuario.pode("leads.manage"):
        # Aqui item_id é o lead_id (uma notificação por lead, não por
        # mensagem) -- marca todas as mensagens não lidas do cliente
        # daquele lead, mesma query de
        # portal_cliente.marcar_mensagens_portal_lidas. leads.manage (não
        # .view): achado do Codex review (PR #91) -- o endpoint
        # equivalente já exige .manage, e .view é só consulta no catálogo
        # de permissões; um perfil só-leitura não deveria conseguir
        # apagar o sinal de pendência antes de quem pode atender de fato.
        filtros_lead = [Lead.id == item_id, Lead.organizacao_id == organizacao_id]
        if usuario.perfil != "administrador" and not usuario.superadmin:
            filtros_lead.append(Lead.responsavel_id == usuario.id)
        lead_existe = (await session.execute(select(Lead.id).where(*filtros_lead))).scalar_one_or_none()
        if lead_existe is None:
            raise HTTPException(404, "Notificação não encontrada")
        mensagens = (
            await session.execute(
                select(MensagemClientePortal).where(
                    MensagemClientePortal.lead_id == item_id,
                    MensagemClientePortal.organizacao_id == organizacao_id,
                    MensagemClientePortal.autor_tipo == "cliente",
                    MensagemClientePortal.lida_em.is_(None),
                )
            )
        ).scalars().all()
        for mensagem in mensagens:
            mensagem.lida_em = agora
    else:
        raise HTTPException(404, "Notificação não encontrada")
    await session.commit()
    return {"lida": True}


@router.post("/notificacoes/{fonte}/{item_id}/nao-lida")
async def marcar_notificacao_nao_lida(fonte: str, item_id: int, session: SessionDep, usuario: DashboardDep) -> dict:
    """Reverte uma notificação da central para o estado não lida."""
    organizacao_id = getattr(usuario, "organizacao_id", 1)
    if fonte == "juridico" and usuario.pode("legal.view"):
        item = (
            await session.execute(
                select(NotificacaoJuridica).where(
                    NotificacaoJuridica.id == item_id,
                    NotificacaoJuridica.organizacao_id == organizacao_id,
                    or_(
                        NotificacaoJuridica.destinatario_id.is_(None),
                        NotificacaoJuridica.destinatario_id == usuario.id,
                    ),
                )
            )
        ).scalar_one_or_none()
        if item is None:
            raise HTTPException(404, "Notificação não encontrada")
        item.status = "nova"
        item.lida_em = None
        item.lida_por = None
    elif fonte == "sistema":
        await _alterar_leitura_alerta(session, usuario, item_id, lida=False)
    else:
        raise HTTPException(404, "Notificação não encontrada")
    await session.commit()
    return {"lida": False}


@router.post("/notificacoes/marcar-todas")
async def marcar_todas_notificacoes(
    session: SessionDep,
    usuario: DashboardDep,
    lida: bool,
) -> dict:
    """Marca ou reverte em lote todas as notificações visíveis ao usuário."""
    organizacao_id = getattr(usuario, "organizacao_id", 1)
    agora = datetime.now(UTC)
    afetadas = 0

    if usuario.pode("legal.view"):
        filtros = [
            NotificacaoJuridica.organizacao_id == organizacao_id,
            NotificacaoJuridica.status != "arquivada",
            or_(
                NotificacaoJuridica.destinatario_id.is_(None),
                NotificacaoJuridica.destinatario_id == usuario.id,
            ),
            NotificacaoJuridica.lida_em.is_(None) if lida else NotificacaoJuridica.lida_em.is_not(None),
        ]
        juridicas = (await session.execute(select(NotificacaoJuridica).where(*filtros))).scalars().all()
        for item in juridicas:
            item.status = "lida" if lida else "nova"
            item.lida_em = agora if lida else None
            item.lida_por = usuario.ator if lida else None
            afetadas += 1

    escopo_alertas = _escopo_alertas_sistema(usuario)
    if escopo_alertas is not None:
        leitura_sql = _alerta_lido_no_banco(usuario.id)
        alertas = (
            await session.execute(
                select(AlertaSistema)
                .where(
                    escopo_alertas,
                    AlertaSistema.resolvido_em.is_(None),
                    ~leitura_sql if lida else leitura_sql,
                )
                .order_by(AlertaSistema.id)
                .with_for_update()
            )
        ).scalars().all()
        for item in alertas:
            if _lido_pelo_usuario(item, usuario.id) != lida:
                _marcar_lido_pelo_usuario(item, usuario.id, lida)
                afetadas += 1

    # "Marcar todas como não lidas" não se aplica a mensagens do portal --
    # reverter exigiria escolher qual mensagem específica desmarcar entre
    # várias, ambíguo (mesma razão de marcar_notificacao_nao_lida não
    # cobrir esta fonte). leads.manage (não .view): mesmo achado do Codex
    # review (PR #91) do bloco de marcar_notificacao_lida acima -- só
    # quem pode gerenciar o lead deveria conseguir apagar o sinal de
    # mensagem pendente em lote.
    if usuario.pode("leads.manage") and lida:
        filtros_mensagens = [
            Lead.organizacao_id == organizacao_id,
            MensagemClientePortal.autor_tipo == "cliente",
            MensagemClientePortal.lida_em.is_(None),
        ]
        if usuario.perfil != "administrador" and not usuario.superadmin:
            filtros_mensagens.append(Lead.responsavel_id == usuario.id)
        mensagens = (
            (
                await session.execute(
                    select(MensagemClientePortal)
                    .join(Lead, Lead.id == MensagemClientePortal.lead_id)
                    .where(*filtros_mensagens)
                )
            )
            .scalars()
            .all()
        )
        for mensagem in mensagens:
            mensagem.lida_em = agora
            afetadas += 1

    await session.commit()
    return {"afetadas": afetadas, "lida": lida}
