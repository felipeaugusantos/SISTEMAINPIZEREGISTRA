import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models import StatusLead, TipoProcesso
from app.trademarks.analysis_workflow import AcaoWorkflowAnalise, EstadoAnalise
from app.trademarks.model_status import StatusModelo


def _cpf_valido(digitos: str) -> bool:
    """Dígito verificador do CPF (módulo 11). Achado P1 da auditoria de Leads
    (03/09/2026): antes só o tamanho (11 dígitos) era checado -- "11111111111"
    passava como válido."""
    if len(digitos) != 11 or len(set(digitos)) == 1:
        return False

    def _dv(base: str, pesos: range) -> str:
        soma = sum(int(d) * p for d, p in zip(base, pesos, strict=True))
        resto = (soma * 10) % 11
        return str(resto if resto < 10 else 0)

    dv1 = _dv(digitos[:9], range(10, 1, -1))
    dv2 = _dv(digitos[:9] + dv1, range(11, 1, -1))
    return digitos[-2:] == dv1 + dv2


def _cnpj_valido(digitos: str) -> bool:
    """Dígito verificador do CNPJ (módulo 11, pesos 5..2/9..2)."""
    if len(digitos) != 14 or len(set(digitos)) == 1:
        return False

    def _dv(base: str, pesos: list[int]) -> str:
        soma = sum(int(d) * p for d, p in zip(base, pesos, strict=True))
        resto = soma % 11
        return "0" if resto < 2 else str(11 - resto)

    pesos1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    pesos2 = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    dv1 = _dv(digitos[:12], pesos1)
    dv2 = _dv(digitos[:12] + dv1, pesos2)
    return digitos[-2:] == dv1 + dv2


class DadosComplementaresRegistrabilidadeUpdate(BaseModel):
    forma_apresentacao: Literal["nominativa", "mista", "figurativa", "tridimensional", "posicao"] | None = None
    descricao_visual: str | None = Field(default=None, max_length=2000)
    significado: str | None = Field(default=None, max_length=2000)
    produtos_servicos: str | None = Field(default=None, max_length=4000)
    requerente_tipo: Literal["pessoa_fisica", "pessoa_juridica"] | None = None
    atividade_requerente: str | None = Field(default=None, max_length=2000)
    atividade_compativel: bool | None = None
    usa_simbolo_oficial: bool | None = None
    conteudo_potencialmente_ofensivo: bool | None = None
    termo_generico_descritivo: bool | None = None
    possui_alegacao_origem_qualidade: bool | None = None
    alegacao_comprovavel: bool | None = None
    usa_nome_ou_imagem_terceiro: bool | None = None
    usa_obra_terceiro: bool | None = None
    usa_indicacao_geografica: bool | None = None
    possui_autorizacoes: bool | None = None
    documentos_obrigatorios_disponiveis: bool | None = None
    deposito_realizado: bool = False
    numero_pedido: str | None = Field(default=None, max_length=50)
    oposicao_identificada: bool | None = None

    @field_validator(
        "descricao_visual",
        "significado",
        "produtos_servicos",
        "atividade_requerente",
        "numero_pedido",
        mode="before",
    )
    @classmethod
    def limpar_textos_opcionais(cls, valor: str | None) -> str | None:
        return valor.strip() or None if isinstance(valor, str) else valor


class WorkflowAnaliseUpdate(BaseModel):
    action: AcaoWorkflowAnalise
    versao_relatorio: int | None = Field(default=None, ge=1)
    notes: str | None = Field(default=None, min_length=3, max_length=4000)

    @field_validator("notes")
    @classmethod
    def limpar_notas_workflow(cls, valor: str | None) -> str | None:
        return valor.strip() if valor is not None else None


class WorkflowAnaliseResponse(BaseModel):
    state: EstadoAnalise
    review_required: bool
    validated_by: str | None
    validated_at: datetime | None
    notes: str | None
    report_version: int | None = None
    history: list[dict] = Field(default_factory=list)


class BrandingConfig(BaseModel):
    nome_exibido: str | None = Field(default=None, min_length=2, max_length=80)
    cor_primaria: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    logo_url: str | None = Field(default=None, max_length=500)
    cnpj: str | None = Field(default=None, max_length=30)
    endereco: str | None = Field(default=None, max_length=300)
    telefone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=254)
    site: str | None = Field(default=None, max_length=200)
    atividade: str | None = Field(default=None, max_length=150)
    fundacao: str | None = Field(default=None, max_length=20)

    @field_validator("nome_exibido", "logo_url", mode="before")
    @classmethod
    def limpar_opcionais(cls, valor: str | None) -> str | None:
        return valor.strip() or None if isinstance(valor, str) else valor

    @field_validator("logo_url")
    @classmethod
    def validar_logo(cls, valor: str | None) -> str | None:
        recurso = valor and (
            valor.startswith("/static/")
            or valor == "/v1/tenant/logo"
            or valor.startswith("/v1/tenant/logo?")
        )
        if valor and not (valor.startswith("https://") or recurso):
            raise ValueError("A logo deve usar HTTPS ou um recurso interno autorizado")
        return valor


class TitularResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    nome: str
    pais: str | None


class MovimentacaoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    codigo_despacho: str | None
    descricao: str
    data_rpi: date
    numero_rpi: int


class ClassificacaoMarcaResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sistema: str
    codigo: str
    edicao: str | None
    especificacao: str | None
    status: str | None


class ProcessoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    numero: str
    tipo: TipoProcesso
    titulo: str | None
    data_deposito: date | None
    situacao: str | None
    situacao_normalizada: str | None
    relevancia_situacao: str | None
    fonte: str
    apresentacao: str | None
    natureza: str | None
    elemento_nominativo: str | None
    procurador: str | None
    imagem_url: str | None
    atualizado_em: datetime
    titulares: list[TitularResponse]
    movimentacoes: list[MovimentacaoResponse]
    classificacoes: list[ClassificacaoMarcaResponse]


class ProcessoResumo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    numero: str
    tipo: TipoProcesso
    titulo: str | None
    data_deposito: date | None
    situacao: str | None
    situacao_normalizada: str | None = None
    relevancia_situacao: str | None = None
    atualizado_em: datetime
    titulares: list[TitularResponse]


class ResultadoBusca(BaseModel):
    total: int
    limite: int
    deslocamento: int
    itens: list[ProcessoResumo]


class LeadCreate(BaseModel):
    nome: str = Field(min_length=2, max_length=150)
    email: str = Field(min_length=5, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    telefone: str = Field(min_length=10, max_length=30)
    marca: str = Field(default="", max_length=200)
    processo_numero: str | None = Field(default=None, max_length=50)
    origem: Literal["resultados", "processo", "geral", "landing"] = "resultados"
    tipo_interesse: TipoProcesso | None = None
    aceite_privacidade: Literal[True]
    website: str = Field(default="", max_length=200)
    utm_source: str | None = Field(default=None, max_length=100)
    utm_medium: str | None = Field(default=None, max_length=100)
    utm_campaign: str | None = Field(default=None, max_length=100)

    @field_validator("nome", "email", "telefone", "marca")
    @classmethod
    def remover_espacos(cls, valor: str) -> str:
        return valor.strip()

    @field_validator("utm_source", "utm_medium", "utm_campaign")
    @classmethod
    def normalizar_utm(cls, valor: str | None) -> str | None:
        if valor is None:
            return None
        return valor.strip() or None

    @field_validator("processo_numero")
    @classmethod
    def normalizar_processo_numero(cls, valor: str | None) -> str | None:
        if valor is None:
            return None
        return valor.strip() or None

    @field_validator("telefone")
    @classmethod
    def validar_telefone(cls, valor: str) -> str:
        digitos = "".join(caractere for caractere in valor if caractere.isdigit())
        if not 10 <= len(digitos) <= 15:
            raise ValueError("Informe um telefone válido com DDD")
        return valor


class LeadPublicoResponse(BaseModel):
    """Resposta de POST /v1/leads (formulário público, sem autenticação).

    Achado crítico da Fase 12 (auditoria da Consulta de marcas,
    22/09/2026): esse endpoint reaproveitava LeadResponse (o schema
    interno completo, com notas de vendas, motivo de perda, tags, status/
    fase do funil e responsavel_id) como resposta. Como a busca de
    duplicidade casa por e-mail/telefone sem nenhuma prova de identidade,
    bastava conhecer o e-mail ou telefone de alguém já cadastrado como
    lead para receber de volta todo o histórico interno de CRM daquela
    pessoa. Este schema só devolve o que o próprio remetente acabou de
    enviar -- nunca dado que já existia no registro antes desta chamada.

    Achado P1 do review do Codex na PR #105: mesmo sem os campos
    internos, ecoar o "id" e o "criado_em" REAIS de um registro
    pré-existente já funciona como oráculo -- confirma que aquele
    e-mail/telefone já era lead na organização e revela desde quando.
    Por isso id/criado_em são opcionais e só vêm preenchidos quando o
    lead foi criado NESTA chamada (nunca ao casar com um já existente).
    """

    model_config = ConfigDict(from_attributes=True)

    id: int | None = None
    nome: str
    email: str
    telefone: str
    marca: str
    criado_em: datetime | None = None


class LeadResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nome: str
    email: str
    telefone: str
    documento: str | None = None
    empresa_id: int | None = None
    contato_id: int | None = None
    empresa: str | None
    marca: str
    atividade: str | None
    processo_numero: str | None
    origem: str
    tipo_interesse: TipoProcesso | None
    status: StatusLead
    fase: str = "contato_inicial"
    resultado: str | None = None
    motivo_perda: str | None = None
    motivo_perda_detalhe: str | None = None
    aceite_marketing: bool
    responsavel_id: int | None = None
    responsavel_nome: str | None = None
    notas: str | None = None
    proxima_acao_em: datetime | None = None
    ultimo_contato_em: datetime | None = None
    tags: list[str] = Field(default_factory=list)
    logo_cliente_url: str | None = None
    arquivado_em: datetime | None = None
    total_pesquisas: int = 0
    ultima_pesquisa: "PesquisaLeadResumo | None" = None
    ultima_pesquisa_em: datetime | None = None
    risco_mais_alto: str | None = None
    risco_mais_alto_pontuacao: int | None = None
    relatorios_completos_gerados: int = 0
    mensagens_portal_pendentes: int = 0
    processo_vinculado_pendente: bool = False
    exclusao_pendente: bool = False
    pesquisas: list["PesquisaLeadResumo"] = Field(default_factory=list)
    criado_em: datetime
    atualizado_em: datetime

    @field_validator("aceite_marketing", mode="before")
    @classmethod
    def marketing_nao_informado(cls, valor: bool | None) -> bool:
        return bool(valor)

    @field_validator("tags", mode="before")
    @classmethod
    def tags_nao_informadas(cls, valor: list[str] | None) -> list[str]:
        return valor or []

    @field_validator("fase", mode="before")
    @classmethod
    def fase_nao_informada(cls, valor: str | None) -> str:
        return valor or "contato_inicial"


TipoPesquisaMarca = Literal["exata", "radical", "completa"]


class PesquisaMarcaCreate(BaseModel):
    nome: str = Field(min_length=2, max_length=150)
    empresa: str | None = Field(default=None, max_length=200)
    email_corporativo: str = Field(
        min_length=5,
        max_length=254,
        pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$",
    )
    telefone: str = Field(min_length=10, max_length=30)
    marca: str = Field(min_length=2, max_length=200)
    atividade: str = Field(min_length=3, max_length=500)
    aceite_privacidade: Literal[True]
    aceite_marketing: bool = False
    website: str = Field(default="", max_length=200)

    @field_validator("nome", "email_corporativo", "telefone", "marca", "atividade")
    @classmethod
    def remover_espacos_pesquisa(cls, valor: str) -> str:
        return valor.strip()

    @field_validator("empresa")
    @classmethod
    def remover_espacos_opcionais(cls, valor: str | None) -> str | None:
        if valor is None:
            return None
        return valor.strip() or None

    @field_validator("email_corporativo")
    @classmethod
    def normalizar_email(cls, valor: str) -> str:
        return valor.lower()

    @field_validator("telefone")
    @classmethod
    def validar_telefone_corporativo(cls, valor: str) -> str:
        digitos = "".join(caractere for caractere in valor if caractere.isdigit())
        if not 10 <= len(digitos) <= 15:
            raise ValueError("Informe um telefone corporativo válido com DDD")
        return valor


class PesquisaMarcaCriada(BaseModel):
    id: str
    relatorio_url: str
    relatorio_token: str | None = None
    lead_id: int | None = None
    duplicada: bool = False
    pesquisa_original_id: str | None = None
    marca: str | None = None
    classe_nice: str | None = None


class RecuperacaoAcessoPesquisaCreate(BaseModel):
    email_corporativo: str = Field(
        min_length=5,
        max_length=254,
        pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$",
    )
    marca: str = Field(min_length=2, max_length=200)

    @field_validator("email_corporativo", "marca")
    @classmethod
    def remover_espacos_recuperacao(cls, valor: str) -> str:
        return valor.strip()


class RecuperacaoAcessoPesquisaConfirmar(RecuperacaoAcessoPesquisaCreate):
    codigo: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class RecuperacaoAcessoPesquisaResposta(BaseModel):
    detalhe: str


class ClasseNiceCandidataResponse(BaseModel):
    codigo: str
    titulo: str
    tipo: Literal["produto", "serviço"]
    termos_encontrados: list[str]
    confianca: float = Field(default=0, ge=0, le=1)


class AfinidadeClassesResponse(BaseModel):
    nivel: str
    rotulo: str
    justificativa: str
    revisao: str
    classes_atividade: list[str]
    classes_processo: list[str]


class FatorScoreBuscaResponse(BaseModel):
    regra: str
    peso: float
    evidencia: dict[str, object]


class EvidenciasBuscaResponse(BaseModel):
    termo_original: str
    expressao_completa: str
    radicais: list[str]
    variacoes: list[str]
    nomes_identicos: int
    expressoes_completas: int
    ocorrencias_por_radical: int
    criterios_considerados: list[str]
    versao_algoritmo: str
    estrategias_executadas: list[str] = Field(default_factory=list)
    termos_consultados: list[str] = Field(default_factory=list)
    limiar_trigrama: float = Field(default=0.30, ge=0, le=1)
    ranking: dict[str, object] = Field(default_factory=dict)
    revisao_humana_obrigatoria: bool = True
    natureza: str = "triagem_tecnica_de_anterioridades"
    parecer_juridico_definitivo: bool = False


class QualidadeBaseResponse(BaseModel):
    status: Literal["adequada", "atencao", "bloqueada"]
    ultima_rpi: int | None
    data_ultima_rpi: date | None
    importada_em: datetime | None
    idade_dias: int | None
    total_processos_marca: int
    deposito_mais_antigo: date | None
    deposito_mais_recente: date | None
    depositos_futuros: int = 0
    ocorrencias_sem_titulo: int
    ocorrencias_sem_situacao: int
    ocorrencias_sem_classe: int
    completude_resultados: float = Field(default=0, ge=0, le=1)
    pontuacao_qualidade: float = Field(default=0, ge=0, le=1)
    apta_para_modelo: bool = False
    avisos: list[str] = Field(default_factory=list)


class ConclusaoIndicativaResponse(BaseModel):
    nivel: str
    titulo: str
    resumo: str
    revisao_humana_recomendada: bool


class EstimativaRegistrabilidadeResponse(BaseModel):
    indicador_historico_registrabilidade: float = Field(ge=0, le=1)
    probabilidade_deferimento: float = Field(ge=0, le=1, deprecated=True)
    probabilidade_inferior: float | None = Field(default=None, ge=0, le=1)
    probabilidade_superior: float | None = Field(default=None, ge=0, le=1)
    nivel: Literal["favoravel", "atencao", "alto_risco", "critico"]
    confianca: float = Field(ge=0, le=1)
    confianca_rotulo: Literal["baixa", "media", "alta"] = "baixa"
    cobertura_entrada: float = Field(default=0, ge=0, le=1)
    modelo_versao: str
    modelo_status: StatusModelo
    escopo: Literal["deferimento_exame_merito"] = "deferimento_exame_merito"
    amostras_referencia: int = Field(default=0, ge=0)
    corte_dados: date | None = None
    revisao_humana_obrigatoria: bool = False
    fatores_principais: list[dict]
    aviso: str = (
        "Indicador histórico de registrabilidade baseado em decisões publicadas com "
        "características semelhantes. Não representa previsão ou garantia de decisão do INPI."
    )


class MotivoPrognosticoResponse(BaseModel):
    criterio: str
    conclusao: str
    referencia: str


class MotivoVeredictoResponse(BaseModel):
    codigo: str
    descricao: str


class VeredictoPublicoResponse(BaseModel):
    """Fase 1 da auditoria (04/09/2026): ponto único de veredito público,
    consumido igualmente pela tela e pelo PDF -- ver app/trademarks/veredito.py
    para as regras formais adotadas. Substitui, para fins de apresentação ao
    cliente, os 4 vereditos parciais que existiam antes (conclusao,
    estimativa_registrabilidade, prognostico_registrabilidade,
    analise_consolidada.situacao) -- esses campos continuam no payload por
    compatibilidade, mas não devem mais ser lidos como veredito final."""

    veredito: Literal["FAVORAVEL", "DESFAVORAVEL", "INCONCLUSIVO"]
    motivo_principal: str
    motivos: list[MotivoVeredictoResponse] = Field(default_factory=list)
    pontos_atencao: list[MotivoVeredictoResponse] = Field(default_factory=list)
    origem: Literal["motor_automatico", "parecer_humano"]
    data_base_rpi: date | None = None
    versao_regras: str
    limitacoes: list[str] = Field(default_factory=list)
    responsavel_validacao: str | None = None


class PrognosticoRegistrabilidadeResponse(BaseModel):
    veredito: Literal["favoravel", "atencao", "desfavoravel"]
    titulo: str
    resumo: str
    motivos: list[MotivoPrognosticoResponse] = Field(default_factory=list)
    pendencias: list[str] = Field(default_factory=list)
    versao_matriz: str | None = None
    ressalva: str


class MarcaRelatorioItem(ProcessoResumo):
    apresentacao: str | None
    natureza: str | None
    classificacoes: list[ClassificacaoMarcaResponse]
    criterios_encontro: list[str] = Field(default_factory=list)
    score_busca: float = Field(default=0, ge=0, le=100)
    score_busca_versao: str = ""
    fatores_score_busca: list[FatorScoreBuscaResponse] = Field(default_factory=list)
    alto_renome: bool = False
    afinidade_classes: AfinidadeClassesResponse | None = None
    relevancia: Literal["critica", "alta", "media", "baixa"] = "baixa"
    relevancia_rotulo: str = "Baixa relevância aparente"
    justificativas_relevancia: list[str] = Field(default_factory=list)
    url_detalhe: str | None = None
    url_busca_oficial: str | None = None
    ultima_rpi: int | None = None
    data_ultima_rpi: date | None = None


class RelatorioMarcaResponse(BaseModel):
    id: str
    versao: int = 1
    schema_versao: str = "relatorio-marca-4.4"
    gerado_em: datetime | None = None
    conteudo_hash: str = ""
    marca: str
    atividade: str
    tipo_pesquisa: TipoPesquisaMarca
    classe_nice: str | None
    criado_em: datetime
    ultima_rpi: int | None
    classes_atividade: list[ClasseNiceCandidataResponse]
    matriz_afinidade_status: str
    alto_renome_atualizado_em: datetime | None
    total: int
    limite_exibido: int
    itens: list[MarcaRelatorioItem]
    evidencias_busca: EvidenciasBuscaResponse | None = None
    qualidade_base: QualidadeBaseResponse | None = None
    conclusao: ConclusaoIndicativaResponse | None = None
    risco_pontuacao: int | None = Field(default=None, ge=0, le=100)
    risco_nivel: str | None = None
    principais_conflitos_risco: list[dict] = Field(default_factory=list)
    estimativa_status: Literal["disponivel", "validacao_interna", "indisponivel"] = "validacao_interna"
    estimativa_mensagem: str = (
        "O modelo estatístico permanece em validação interna. Nenhum indicador histórico é "
        "exibido até que os critérios mínimos de dados, calibração e revisão humana sejam "
        "atendidos."
    )
    estimativa_registrabilidade: EstimativaRegistrabilidadeResponse | None = None
    prognostico_registrabilidade: PrognosticoRegistrabilidadeResponse | None = None
    analise_consolidada: dict | None = None
    veredito_publico: VeredictoPublicoResponse | None = None


class DisclaimerEstrategicoResponse(BaseModel):
    codigo: str
    titulo: str
    texto: str


class AnaliseConsolidadaPublicaResponse(BaseModel):
    """Leitura client-safe de analise_consolidada -- mesma decisão unificada
    (Favorável/Desfavorável/Inconclusiva) mostrada na Central de Análise interna,
    sem os campos internos (matriz completa, parecer humano, dados brutos)."""

    situacao_codigo: str
    situacao_rotulo: str
    situacao_explicacao: str
    situacao_origem: str = "analise_automatica"
    titulo: str
    recomendacao: str
    diretriz_acao: str | None = None
    diretriz_acao_rotulo: str | None = None
    disclaimers: list[DisclaimerEstrategicoResponse] = Field(default_factory=list)


class ResumoPublicoMarcaResponse(BaseModel):
    id: str
    versao: int = 1
    schema_versao: str = "resumo-publico-marca-1.3"
    gerado_em: datetime | None = None
    marca: str
    atividade: str
    criado_em: datetime
    ultima_rpi: int | None
    classes_atividade: list[ClasseNiceCandidataResponse]
    total: int
    evidencias_busca: EvidenciasBuscaResponse | None = None
    qualidade_base: QualidadeBaseResponse | None = None
    conclusao: ConclusaoIndicativaResponse | None = None
    risco_pontuacao: int | None = Field(default=None, ge=0, le=100)
    risco_nivel: str | None = None
    # Triagem determinística separada do indicador histórico supervisionado.
    prognostico_registrabilidade: PrognosticoRegistrabilidadeResponse | None = None
    # Veredito único (Favorável/Desfavorável/Inconclusiva) -- substitui, para o
    # cliente, a leitura de "conclusao"/"prognostico_registrabilidade" acima como
    # fonte de verdade sobre a situação do registro; os dois campos anteriores
    # ficam só por compatibilidade com integrações existentes.
    analise_consolidada: AnaliseConsolidadaPublicaResponse | None = None
    detalhes_internos_disponiveis: bool = True


class LeadListResponse(BaseModel):
    total: int
    total_global: int = 0
    pesquisas_total: int = 0
    deslocamento: int = 0
    limite: int = 50
    tem_mais: bool = False
    itens: list[LeadResponse]
    por_status: dict[str, int]
    acoes: dict[str, bool] = Field(default_factory=dict)


# --- Fase 1 do Radar de Prospecção (03/09/2026) -----------------------------


class ProspectCreate(BaseModel):
    razao_social: str = Field(min_length=2, max_length=200)
    nome_fantasia: str | None = Field(default=None, max_length=200)
    cnpj: str | None = Field(default=None, max_length=18)
    cnae_principal: str | None = Field(default=None, max_length=10)
    cnaes_secundarios: list[str] = Field(default_factory=list)
    porte: str | None = Field(default=None, max_length=20)
    situacao_cadastral: str | None = Field(default=None, max_length=20)
    data_abertura: date | None = None
    uf: str | None = Field(default=None, max_length=2)
    cidade: str | None = Field(default=None, max_length=120)
    telefone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=254)
    site: str | None = Field(default=None, max_length=200)

    @field_validator("razao_social", "nome_fantasia", "cidade", "site", mode="before")
    @classmethod
    def _limpar_texto(cls, valor: object) -> object:
        return valor.strip() if isinstance(valor, str) else valor

    @field_validator("uf", mode="before")
    @classmethod
    def _normalizar_uf(cls, valor: object) -> object:
        return valor.strip().upper() if isinstance(valor, str) else valor

    @field_validator("email", mode="before")
    @classmethod
    def _normalizar_email(cls, valor: object) -> object:
        return valor.strip().lower() or None if isinstance(valor, str) else valor

    @field_validator("cnpj")
    @classmethod
    def _validar_cnpj(cls, valor: str | None) -> str | None:
        if valor is None:
            return None
        digitos = "".join(item for item in valor if item.isdigit())
        if not digitos:
            return None
        if len(digitos) != 14:
            raise ValueError("Informe um CNPJ com 14 dígitos")
        if not _cnpj_valido(digitos):
            raise ValueError("CNPJ inválido (dígito verificador não confere)")
        return digitos


class SupressaoProspeccaoCreate(BaseModel):
    """Achado FASE5-5 da auditoria (04/09/2026): opt-out de prospecção --
    pelo menos cnpj ou email precisa vir preenchido."""

    cnpj: str | None = Field(default=None, max_length=18)
    email: str | None = Field(default=None, max_length=254)
    motivo: str | None = Field(default=None, max_length=200)

    @field_validator("email", mode="before")
    @classmethod
    def _normalizar_email(cls, valor: object) -> object:
        return valor.strip().lower() or None if isinstance(valor, str) else valor

    @field_validator("cnpj")
    @classmethod
    def _validar_cnpj(cls, valor: str | None) -> str | None:
        # Achado P1 da Fase 16.1 (24/09/2026): antes só tirava os não-dígitos,
        # sem checar tamanho/dígito verificador -- um CNPJ digitado errado
        # (ex.: "123") criava uma supressão inerte, já que _esta_suprimido
        # compara por igualdade exata contra Prospect.cnpj (sempre 14 dígitos
        # válidos). Mesma validação de ProspectCreate.
        if valor is None:
            return None
        digitos = "".join(item for item in valor if item.isdigit())
        if not digitos:
            return None
        if len(digitos) != 14:
            raise ValueError("Informe um CNPJ com 14 dígitos")
        if not _cnpj_valido(digitos):
            raise ValueError("CNPJ inválido (dígito verificador não confere)")
        return digitos

    @model_validator(mode="after")
    def _exige_identificador(self) -> "SupressaoProspeccaoCreate":
        if not self.cnpj and not self.email:
            raise ValueError("Informe cnpj ou email para suprimir.")
        return self


class SupressaoProspeccaoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    cnpj: str | None
    email: str | None
    motivo: str | None
    criado_por: str
    criado_em: datetime


class SupressaoProspeccaoListResponse(BaseModel):
    """Achado P2 da Fase 16.1 (24/09/2026): a listagem devolvia só os 50
    primeiros registros (limite fixo, sem paginação) -- organizações com mais
    de 50 opt-outs não conseguiam inspecionar nem remover os mais antigos
    pela tela de gerenciamento recém-criada."""

    total: int
    limite: int
    deslocamento: int
    itens: list[SupressaoProspeccaoResponse]


class PrimeiroContatoRequest(BaseModel):
    canal: Literal["email", "whatsapp"]
    assunto: str | None = Field(default=None, max_length=200)
    mensagem: str = Field(min_length=10, max_length=3000)


class ProspectStatusUpdate(BaseModel):
    status: Literal["rejeitado"]
    motivo_descarte: str = Field(min_length=2, max_length=30)


class ProspectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    razao_social: str
    nome_fantasia: str | None
    cnpj: str | None
    cnae_principal: str | None
    cnae_principal_descricao: str | None = None
    cnaes_secundarios: list[str]
    porte: str | None
    situacao_cadastral: str | None
    data_abertura: date | None
    uf: str | None
    cidade: str | None
    telefone: str | None
    email: str | None
    site: str | None
    status: str
    motivo_descarte: str | None
    responsavel_id: int | None
    responsavel_nome: str | None = None
    lead_id: int | None
    empresa_crm_id: int | None
    duplicado_de_id: int | None
    fonte_id: int | None = None
    campanha_id: int | None = None
    presenca_digital: dict | None = None
    triagem_marca_status: str | None = None
    triagem_marca_em: datetime | None = None
    score: float | None = None
    score_detalhe: dict | None = None
    score_calculado_em: datetime | None = None
    criado_em: datetime
    atualizado_em: datetime


class ProspectListResponse(BaseModel):
    total: int
    limite: int
    deslocamento: int
    itens: list[ProspectResponse]


# --- Fase 1 do roadmap pos-auditoria do CRM (06/09/2026): central de
# duplicidades -- os campos Prospect.duplicado_de_id/StatusProspect.DUPLICADO
# ja existiam no schema desde a Fase 1 do Radar (03/09/2026), mas nenhum
# codigo jamais os escrevia (achado da auditoria completa do CRM). ---


class GrupoDuplicataProspect(BaseModel):
    criterio: Literal["cnpj", "email", "telefone"]
    valor: str
    itens: list[ProspectResponse]


class DuplicatasProspectResponse(BaseModel):
    grupos: list[GrupoDuplicataProspect]


class MesclarProspectRequest(BaseModel):
    duplicado_id: int = Field(..., ge=1)


# --- Fase 2 do Radar de Prospecção (03/09/2026) -- fontes e campanhas -------


class CriteriosBuscaCampanha(BaseModel):
    cnae_principal: str | None = Field(default=None, max_length=10)
    # Achado do usuário: coleta só aceitava 1 UF/cidade por campanha -- o
    # cache de CNPJ/RFB já é nacional (ver app/worker.py), então uma
    # campanha pode buscar em várias UFs/cidades de uma vez.
    uf: list[str] = Field(default_factory=list)
    cidade: list[str] = Field(default_factory=list)
    porte: Literal["nao_informado", "micro", "pequeno", "demais"] | None = None
    data_abertura_de: date | None = None
    data_abertura_ate: date | None = None

    @field_validator("uf", mode="before")
    @classmethod
    def _normalizar_uf(cls, valor: object) -> object:
        brutos = valor if isinstance(valor, list) else ([valor] if valor else [])
        return list(dict.fromkeys(item.strip().upper() for item in brutos if isinstance(item, str) and item.strip()))

    @field_validator("cidade", mode="before")
    @classmethod
    def _limpar_cidade(cls, valor: object) -> object:
        brutos = valor if isinstance(valor, list) else ([valor] if valor else [])
        return list(dict.fromkeys(item.strip() for item in brutos if isinstance(item, str) and item.strip()))


class CampanhaProspeccaoCreate(BaseModel):
    nome: str = Field(min_length=2, max_length=120)
    descricao: str | None = Field(default=None, max_length=2000)
    criterios_busca: CriteriosBuscaCampanha = Field(default_factory=CriteriosBuscaCampanha)
    meta_prospects: int | None = Field(default=None, ge=1)

    @field_validator("nome", "descricao", mode="before")
    @classmethod
    def _limpar_texto(cls, valor: object) -> object:
        return valor.strip() if isinstance(valor, str) else valor


class CampanhaProspeccaoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nome: str
    descricao: str | None
    criterios_busca: dict
    status: str
    meta_prospects: int | None
    criado_por: str | None
    criado_em: datetime
    encerrada_em: datetime | None
    prospects_gerados: int = 0


class CampanhaProspeccaoListResponse(BaseModel):
    total: int
    itens: list[CampanhaProspeccaoResponse]


# --- Fase 5 do Radar de Prospecção (03/09/2026) -- score e aprovação -------


class PoliticaProspeccaoUpdate(BaseModel):
    aprovacao_automatica_ativa: bool
    score_minimo_aprovacao: int | None = Field(default=None, ge=0, le=100)

    @model_validator(mode="after")
    def _exigir_score_quando_ativo(self) -> "PoliticaProspeccaoUpdate":
        if self.aprovacao_automatica_ativa and self.score_minimo_aprovacao is None:
            raise ValueError("Informe score_minimo_aprovacao para ativar a aprovação automática.")
        return self


class PoliticaProspeccaoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    aprovacao_automatica_ativa: bool
    score_minimo_aprovacao: int | None
    atualizado_por: str | None
    atualizado_em: datetime


class ImportacaoCnpjRfbTrigger(BaseModel):
    periodo: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    limite_linhas: int | None = Field(default=None, ge=1)


_ETAPA_ARQUIVO_CNPJ = re.compile(r"^(Carregando empresas|Processando estabelecimentos) (\d+)/10")


def percentual_importacao_cnpj(etapa: str | None) -> int:
    """Empresas: 1% a 40%; estabelecimentos: 40% a 98%; o resto é a finalização."""
    encontrado = _ETAPA_ARQUIVO_CNPJ.match(etapa or "")
    if not encontrado:
        return 1 if etapa else 0
    arquivos = min(int(encontrado.group(2)), 10)
    if encontrado.group(1) == "Carregando empresas":
        return 1 + round(arquivos * 3.9)
    return 40 + round(arquivos * 5.8)


class ImportacaoCnpjRfbResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str
    periodo: str | None
    etapa_atual: str | None
    total_processados: int
    total_validos: int
    erro: str | None
    solicitado_por: str | None
    solicitado_em: datetime
    concluido_em: datetime | None
    percentual: int | None = None

    @model_validator(mode="after")
    def _calcular_percentual(self) -> "ImportacaoCnpjRfbResponse":
        """Pedido do usuário (30/09/2026): a tela só mostrava "Em andamento".
        O ETL tem 20 arquivos conhecidos (Empresas0..9 e Estabelecimentos0..9);
        o percentual sai da etapa gravada pelo worker. Estabelecimentos pesam
        mais (arquivos maiores e com gravação no banco)."""
        if self.status == "concluido":
            self.percentual = 100
        elif self.status == "executando":
            self.percentual = percentual_importacao_cnpj(self.etapa_atual)
        return self


class PesquisaLeadResumo(BaseModel):
    id: str
    marca: str
    atividade: str | None = None
    classe_nice: str | None = None
    duplicada: bool = False
    pesquisa_original_id: str | None = None
    criado_em: datetime
    risco_nivel: str | None = None
    risco_pontuacao: int | None = None
    relatorio_disponivel: bool = False
    relatorio_completo_gerado: bool = False
    relatorio_completo_gerado_em: datetime | None = None
    relatorio_completo_gerado_por: str | None = None
    analysis_state: EstadoAnalise = EstadoAnalise.DRAFT
    review_required: bool = True
    validated_by: str | None = None
    validated_at: datetime | None = None
    relatorio_url: str
    pdf_url: str | None = None
    exclusao_status: str | None = None


class LeadDetalheResponse(LeadResponse):
    pass


class LeadStatusUpdate(BaseModel):
    status: StatusLead | None = None
    responsavel_id: int | None = None
    contato_id: int | None = None
    notas: str | None = Field(default=None, max_length=4000)
    proxima_acao_em: datetime | None = None
    tags: list[str] | None = Field(default=None, max_length=20)
    registrar_contato: bool = False
    documento: str | None = Field(default=None, max_length=30)
    motivo_perda: str | None = Field(default=None, max_length=20)
    motivo_perda_detalhe: str | None = Field(default=None, max_length=500)

    @field_validator("documento")
    @classmethod
    def limpar_documento(cls, valor: str | None) -> str | None:
        if valor is None:
            return None
        digitos = "".join(item for item in valor if item.isdigit())
        if not digitos:
            return None
        if len(digitos) not in (11, 14):
            raise ValueError("Informe um CPF com 11 dígitos ou CNPJ com 14 dígitos")
        if len(digitos) == 11 and not _cpf_valido(digitos):
            raise ValueError("CPF inválido (dígito verificador não confere)")
        if len(digitos) == 14 and not _cnpj_valido(digitos):
            raise ValueError("CNPJ inválido (dígito verificador não confere)")
        return digitos

    @field_validator("notas")
    @classmethod
    def limpar_notas(cls, valor: str | None) -> str | None:
        return valor.strip() or None if valor else None

    @field_validator("tags")
    @classmethod
    def limpar_tags(cls, valor: list[str] | None) -> list[str] | None:
        if valor is None:
            return None
        unicas = []
        for tag in valor:
            limpa = tag.strip()[:40]
            if limpa and limpa.casefold() not in {item.casefold() for item in unicas}:
                unicas.append(limpa)
        return unicas


class AfinidadeClasseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    classe_origem: str
    classe_destino: str
    nivel: str
    justificativa: str
    versao: str
    status_revisao: str
    revisor: str | None
    observacoes_revisao: str | None
    revisado_em: datetime | None


class Fase2AdminResponse(BaseModel):
    alto_renome_vigentes: int
    alto_renome_atualizado_em: datetime | None
    afinidades_pendentes: int
    afinidades_aprovadas: int
    afinidades_rejeitadas: int
    afinidades: list[AfinidadeClasseResponse]


class AfinidadeRevisaoUpdate(BaseModel):
    status_revisao: Literal["aprovada", "rejeitada"]
    revisor: str = Field(min_length=2, max_length=150)
    observacoes_revisao: str = Field(min_length=3, max_length=1000)

    @field_validator("revisor", "observacoes_revisao")
    @classmethod
    def limpar_revisao(cls, valor: str) -> str:
        return valor.strip()


NivelRisco = Literal["baixo", "moderado", "alto", "critico"]


class AvaliacaoRiscoAdminItem(BaseModel):
    id: int
    pesquisa_id: str
    marca: str
    atividade: str
    contato_nome: str
    empresa: str | None
    pontuacao: int
    nivel: NivelRisco
    versao_motor: str
    modo: Literal["sombra"]
    principais_conflitos: list[dict]
    regras_aplicadas: dict
    calculado_em: datetime
    nivel_humano: NivelRisco | None
    avaliador: str | None
    observacoes_humanas: str | None
    avaliado_em: datetime | None
    concordancia: bool | None


class Fase3AdminResponse(BaseModel):
    total_calculadas: int
    total_avaliadas_humanamente: int
    total_concordantes: int
    taxa_concordancia: float | None
    modo: Literal["sombra"]
    versao_motor: str
    itens: list[AvaliacaoRiscoAdminItem]


class AvaliacaoHumanaRiscoUpdate(BaseModel):
    nivel_humano: NivelRisco
    avaliador: str = Field(min_length=2, max_length=150)
    observacoes_humanas: str = Field(min_length=3, max_length=2000)

    @field_validator("avaliador", "observacoes_humanas")
    @classmethod
    def limpar_avaliacao_humana(cls, valor: str) -> str:
        return valor.strip()


class AdminResumoResponse(BaseModel):
    leads_total: int
    leads_novos: int
    pesquisas_total: int
    ultima_rpi: int | None
    alto_renome_vigentes: int
    afinidades_pendentes: int
    riscos_calculados: int
    riscos_elevados: int
    riscos_pendentes_revisao: int
    # Fluxo dos últimos 30 dias e dos 30 anteriores, para a tendência da Visão geral.
    pesquisas_30d: int = 0
    pesquisas_30d_anteriores: int = 0
    leads_30d: int = 0
    leads_30d_anteriores: int = 0
    riscos_30d: int = 0
    riscos_30d_anteriores: int = 0
    riscos_elevados_30d: int = 0
    riscos_elevados_30d_anteriores: int = 0


class RpiSyncExecucaoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    origem: str
    status: str
    solicitado_por: str | None
    request_id: str | None = None
    execucao_anterior_id: int | None
    rpi_inicio: int | None
    rpi_fim: int | None
    rpi_atual: int | None
    ultima_rpi_oficial: int | None
    ultima_rpi_local_antes: int | None
    ultima_rpi_local_depois: int | None
    edicoes_total: int
    edicoes_processadas: int
    progresso_percentual: float
    registros_processados: int
    titulares_processados: int
    classes_processadas: int
    movimentacoes_processadas: int
    mensagem: str | None
    erro: str | None
    solicitado_em: datetime
    iniciado_em: datetime | None
    heartbeat_em: datetime | None
    finalizado_em: datetime | None
    duracao_segundos: float | None


class RpiSyncSaudeResponse(BaseModel):
    api: bool
    banco: bool
    sincronizador: bool


class RpiSyncAdminResponse(BaseModel):
    status: str
    status_rotulo: str
    status_cor: Literal["verde", "amarelo", "vermelho", "cinza"]
    ultima_rpi_oficial: int | None
    ultima_rpi_local: int | None
    edicoes_atraso: int
    ultima_verificacao_em: datetime | None
    proxima_verificacao_em: datetime | None
    heartbeat_em: datetime | None
    falhas_consecutivas: int
    ultimo_erro: str | None
    intervalo_segundos: int
    saude: RpiSyncSaudeResponse
    execucao_atual: RpiSyncExecucaoResponse | None
    historico: list[RpiSyncExecucaoResponse]


class RpiSyncAcaoResponse(BaseModel):
    id: int
    status: str
    mensagem: str


class RpiHealthResponse(BaseModel):
    status: Literal["ok", "atrasado", "erro", "processando"]
    ultima_rpi_disponivel: int | None
    ultima_rpi_importada: int | None
    ultima_sincronizacao: datetime | None
    idade_dados_horas: float | None
    registros_ultima_importacao: int | None
    duracao_ultima_sincronizacao_segundos: float | None
    status_integridade: str | None
    anomalias: list[dict]
    quantidade_erros: int
    ultimo_erro: str | None
    motivos: list[str]


class EventoAuditoriaResponse(BaseModel):
    request_id: str | None = None
    actor_id: int | None = None
    ator: str
    acao: str
    recurso: str
    resource_type: str | None = None
    resource_id: str | None = None
    sucesso: bool
    status_http: int
    before_state: dict | None = None
    after_state: dict | None = None
    criado_em: datetime


class ProducaoAdminResponse(BaseModel):
    ambiente: str
    requisicoes_24h: int
    erros_24h: int
    taxa_erros_24h: float
    duracao_media_ms_24h: float
    duracao_p95_ms_24h: float
    duracao_maxima_ms_24h: int
    avaliacoes_humanas: int
    divergencias_humanas: int
    taxa_divergencia: float
    relatorios_versionados: int
    pesquisas_com_versao: int
    auditoria_total: int
    auditoria_limite: int
    auditoria_deslocamento: int
    auditoria: list[EventoAuditoriaResponse]


class AvisoVersaoCreate(BaseModel):
    versao: str = Field(min_length=1, max_length=30)
    titulo: str = Field(min_length=1, max_length=200)
    mensagem: str = Field(min_length=1)
    severidade: str = Field(default="info", pattern="^(info|aviso|critico)$")
    critico: bool = False


class AvisoVersaoResponse(BaseModel):
    id: int
    versao: str
    titulo: str
    mensagem: str
    severidade: str
    critico: bool
    ativo: bool
    publicado_em: datetime
    total_usuarios: int
    total_confirmados: int
    pendentes: int
    confirmado_por_mim: bool


class AvisoVersaoConfirmacaoResponse(BaseModel):
    usuario_id: int
    nome: str
    email: str
    confirmado_em: datetime | None = None


class AprendizadoModeloResponse(BaseModel):
    id: int
    versao: str
    algoritmo: str
    status: StatusModelo
    metricas: dict
    dataset: dict
    corte_treino: date | None
    corte_validacao: date | None
    treinado_em: datetime
    ativado_em: datetime | None
    ativado_por: str | None


class AprendizadoRotuloResponse(BaseModel):
    id: int
    processo_numero: str
    marca: str | None
    rotulo: str
    fundamento: str
    confianca: float
    data_referencia: date
    data_decisao: date | None
    numero_rpi: int | None
    despacho_codigo: str | None
    despacho_descricao: str | None
    prioridade_revisao: Literal["alta", "media", "baixa"]
    elegivel_treinamento: bool
    motivo_inelegibilidade: str | None
    classificador_versao: str
    evidencias_classificacao: list[dict] = Field(default_factory=list)
    status_revisao: str
    revisor: str | None
    evidencia_oficial_status: str | None = None
    evidencia_oficial_url: str | None = None
    evidencia_oficial_texto: str | None = None
    evidencia_oficial_hash: str | None = None


class AprendizadoPrevisaoResponse(BaseModel):
    id: int
    pesquisa_id: str
    marca: str
    atividade: str | None
    modelo_versao: str
    modelo_status: StatusModelo
    modo: str
    indicador_historico_registrabilidade: float
    probabilidade_deferimento: float
    probabilidade_inferior: float | None
    probabilidade_superior: float | None
    nivel: str
    confianca: float
    confianca_rotulo: str
    cobertura_entrada: float
    elegivel_cliente: bool
    motivos_inelegibilidade: list[str]
    escopo_estimativa: str
    amostras_referencia: int
    corte_dados: date | None
    fatores_principais: list[dict]
    nivel_humano: str | None
    avaliador: str | None
    observacoes_humanas: str | None
    avaliado_em: datetime | None
    calculado_em: datetime


class AprendizadoControleResponse(BaseModel):
    inferencia_habilitada: bool
    rollout_percentual: int
    exibir_cliente: bool
    minimo_revisoes_humanas: int
    minimo_recall: float
    minimo_especificidade: float
    maximo_brier: float
    maximo_ece: float
    minimo_amostras_modelo: int
    minimo_amostras_teste: int
    largura_maxima_intervalo: float
    minima_cobertura: float
    atualizado_por: str | None
    justificativa: str | None


class AprendizadoAdminResponse(BaseModel):
    total_rotulos: int
    rotulos_deferidos: int
    rotulos_indeferidos: int
    rotulos_revisados: int
    rotulos_prioridade_alta: int
    rotulos_documentais: int
    evidencias_oficiais: int
    evidencias_para_revisao: int
    evidencias_com_erro: int
    total_pares: int
    total_previsoes: int
    previsoes_revisadas: int
    modelo_ativo: AprendizadoModeloResponse | None
    modelos: list[AprendizadoModeloResponse]
    rotulos_pendentes: list[AprendizadoRotuloResponse]
    previsoes: list[AprendizadoPrevisaoResponse]
    controle: AprendizadoControleResponse
    liberacao_cliente_permitida: bool
    bloqueios_liberacao: list[str]


class ConstruirDatasetRequest(BaseModel):
    limite: int = Field(default=3000, ge=300, le=10_000)
    candidatos_por_processo: int = Field(default=12, ge=4, le=30)


class AprendizadoAcaoResponse(BaseModel):
    mensagem: str
    rotulos_processados: int = 0
    pares_processados: int = 0
    modelo: AprendizadoModeloResponse | None = None


class RevisaoRotuloUpdate(BaseModel):
    status_revisao: Literal["aprovada", "rejeitada"]
    rotulo: Literal["deferida", "indeferida"]
    fundamento: Literal[
        "deferimento",
        "deferimento_recurso",
        "conflito_anterior",
        "falta_distintividade",
        "outra_proibicao",
        "indeferimento_nao_especificado",
    ]
    revisor: str | None = Field(default=None, min_length=2, max_length=150)
    observacoes: str = Field(min_length=3, max_length=2000)


class RevisaoPrevisaoUpdate(BaseModel):
    nivel_humano: Literal["favoravel", "atencao", "alto_risco", "critico"]
    avaliador: str = Field(min_length=2, max_length=150)
    observacoes: str = Field(min_length=3, max_length=2000)


class AprendizadoControleUpdate(BaseModel):
    inferencia_habilitada: bool
    rollout_percentual: int = Field(ge=0, le=100)
    exibir_cliente: bool
    minimo_revisoes_humanas: int = Field(ge=10, le=10000)
    minimo_recall: float = Field(ge=0.5, le=1.0)
    minimo_especificidade: float = Field(ge=0.5, le=1.0)
    maximo_brier: float = Field(ge=0.0, le=0.5)
    maximo_ece: float = Field(ge=0.0, le=0.5)
    minimo_amostras_modelo: int = Field(ge=100, le=1000000)
    minimo_amostras_teste: int = Field(ge=20, le=100000)
    largura_maxima_intervalo: float = Field(ge=0.05, le=0.8)
    minima_cobertura: float = Field(ge=0.0, le=1.0)
    justificativa: str = Field(min_length=5, max_length=1000)
