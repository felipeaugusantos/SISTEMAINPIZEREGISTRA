"""Financeiro: contas a pagar/receber, parcelas, baixas, comissões, DRE e cadastros.

O módulo foi dividido por assunto. Este pacote monta o router único e reexporta os
nomes usados por outros módulos e pelos testes, preservando ``app.api.financeiro``.
"""

from fastapi import APIRouter

# Reexportações de compatibilidade (testes e módulos que importam de app.api.financeiro).
from app.api.financeiro.analises import (  # noqa: F401
    _margem,
    obter_custo_processo,
    obter_lucratividade_clientes,
)
from app.api.financeiro.analises import router as _router_analises
from app.api.financeiro.baixas import (  # noqa: F401
    _cancelar_comissao_da_parcela,
    _gerar_comissao_se_aplicavel,
    _parcela,
    _registrar_reativacao_comissao,
    baixar,
    cancelar,
    estornar,
)
from app.api.financeiro.baixas import router as _router_baixas
from app.api.financeiro.cadastros import (  # noqa: F401
    RetribuicaoCreate,
    RetribuicaoInput,
    _categoria_pai,
    _retribuicao_dict,
    _salvar_categoria,
    _salvar_forma_pagamento,
    criar_categoria,
    criar_empresa_financeira,
    criar_forma_pagamento,
    criar_retribuicao,
    editar_categoria,
    editar_forma_pagamento,
    editar_retribuicao,
    listar_categorias,
    listar_empresas_financeiras,
    listar_formas_pagamento,
    listar_retribuicoes,
    pesquisar_empresas_financeiras,
    referencias,
)
from app.api.financeiro.cadastros import router as _router_cadastros
from app.api.financeiro.comissoes import (  # noqa: F401
    listar_comissoes,
    pagar_comissao,
)
from app.api.financeiro.comissoes import router as _router_comissoes
from app.api.financeiro.comum import (  # noqa: F401
    PERFIS_LOG_FINANCEIRO,
    STATUS_CLIENTE,
    ApproveDep,
    ExportDep,
    LeadsManageDep,
    LogDep,
    ManageDep,
    SessionDep,
    ViewDep,
    _atualizar_status,
    _auditar,
    _empresa_cliente,
    _forma_pagamento,
    _mes_seguinte,
    _parcelar,
    _registrar_historico,
    _serializar,
    _validar_parcelamento,
    _validar_referencias,
    exigir_acesso_log_financeiro,
)
from app.api.financeiro.consultas import (  # noqa: F401
    exportar,
    historico_lancamento,
    listar_logs_financeiros,
)
from app.api.financeiro.consultas import router as _router_consultas
from app.api.financeiro.contabil import (  # noqa: F401
    criar_conta_plano,
    listar_contas_contabeis_de_receita,
    listar_plano_contas,
    obter_dre,
    obter_resumo_caixa_dre,
    semear_plano_contas_padrao,
)
from app.api.financeiro.contabil import router as _router_contabil
from app.api.financeiro.contas import router as _router_contas
from app.api.financeiro.fluxo_caixa import router as _router_fluxo_caixa
from app.api.financeiro.importacao import (  # noqa: F401
    COLUNAS_CATEGORIA_LANCTO,
    COLUNAS_COMPETENCIA_LANCTO,
    COLUNAS_CONTA_CONTABIL_LANCTO,
    COLUNAS_DESCRICAO_LANCTO,
    COLUNAS_DOCUMENTO_LANCTO,
    COLUNAS_EMPRESA_LANCTO,
    COLUNAS_FORMA_LANCTO,
    COLUNAS_OBS_LANCTO,
    COLUNAS_PARCELAS_LANCTO,
    COLUNAS_VALOR_LANCTO,
    COLUNAS_VENCIMENTO_LANCTO,
    _parse_data_planilha,
    _parse_valor_planilha,
    importar_lancamentos,
    modelo_importacao_lancamentos,
)
from app.api.financeiro.importacao import router as _router_importacao
from app.api.financeiro.lancamentos import (  # noqa: F401
    _criar_lancamento_individual,
    _datas_geracao_titulos,
    _filtros,
    _quantidade_geracao_titulos,
    criar_lancamento,
    criar_lancamentos_lote,
    editar_lancamento,
    gerar_titulos_recorrentes,
    listar,
)
from app.api.financeiro.lancamentos import router as _router_lancamentos
from app.api.financeiro.schemas import (  # noqa: F401
    BaixaCreate,
    CategoriaCreate,
    EmpresaFinanceiraCreate,
    FormaPagamentoCreate,
    GeracaoTitulosInput,
    Justificativa,
    LancamentoCreate,
    LancamentoLote,
    LancamentoLoteItem,
    LancamentoUpdate,
    PlanoContasCreate,
)
from app.models import (  # noqa: F401
    CategoriaFinanceira,
    ComissaoFinanceira,
    FormaPagamentoFinanceira,
    LancamentoFinanceiro,
    ParcelaFinanceira,
    PlanoContas,
)

router = APIRouter()
router.include_router(_router_lancamentos)
router.include_router(_router_cadastros)
router.include_router(_router_contabil)
router.include_router(_router_importacao)
router.include_router(_router_baixas)
router.include_router(_router_consultas)
router.include_router(_router_analises)
router.include_router(_router_fluxo_caixa)
router.include_router(_router_contas)
router.include_router(_router_comissoes)
