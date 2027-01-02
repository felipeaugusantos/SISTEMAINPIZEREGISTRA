"""Leitor de extrato bancário em CSV, para bancos que não exportam OFX.

Cada banco monta o CSV de um jeito, então o leitor se adapta em vez de exigir um modelo:

- decodifica UTF-8 (com ou sem BOM) e, se não der, Latin-1, que é comum em exportações antigas;
- descobre o separador (``;``, ``,`` ou tabulação) e a linha de cabeçalho, ignorando as linhas
  de título que alguns bancos colocam antes (agência, conta, período);
- reconhece colunas pelos nomes mais comuns (Data, Histórico/Descrição, Valor, Crédito, Débito,
  Tipo, Documento);
- entende datas ``dd/mm/aaaa``, ``dd/mm/aa``, ``aaaa-mm-dd``, ``dd-mm-aaaa`` e ``dd.mm.aaaa`` e
  valores como ``1.234,56``, ``-1234.56``, ``R$ 50,00``, ``(50,00)``, ``50,00-`` e ``50,00 D``.

O sinal vem do valor, de colunas separadas de crédito e débito ou de uma coluna de tipo
(``D``/``C``, "débito", "saída"...). CSV não tem identificador de transação como o FITID do OFX,
então ele é gerado a partir de data, valor, descrição, documento e da ordem entre linhas
idênticas do arquivo: importar de novo o mesmo extrato (ou um que se sobreponha) gera os mesmos
identificadores e não duplica. Linhas que não dá para ler (rodapés como "Saldo final", datas
inválidas, valor zero) não interrompem a leitura: voltam em ``erros`` com o número da linha.
"""

import csv
import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from app.ofx import TransacaoOfx

MAXIMO_LINHAS = 5000
LINHAS_PROCURANDO_CABECALHO = 40

ALIASES = {
    "data": {
        "data",
        "data lancamento",
        "data do lancamento",
        "data movimento",
        "data do movimento",
        "data mov",
        "data transacao",
        "data da transacao",
        "dt",
        "data contabil",
        "data operacao",
    },
    "descricao": {
        "descricao",
        "historico",
        "lancamento",
        "descritivo",
        "memo",
        "detalhes",
        "detalhe",
        "estabelecimento",
        "descricao do lancamento",
        "historico do lancamento",
        "complemento",
    },
    "valor": {"valor", "valor (r$)", "valor r$", "valor rs", "montante", "quantia", "valor do lancamento"},
    "credito": {"credito", "credito (r$)", "entrada", "entradas", "valor credito", "creditos"},
    "debito": {"debito", "debito (r$)", "saida", "saidas", "valor debito", "debitos"},
    "tipo": {
        "tipo",
        "natureza",
        "d/c",
        "dc",
        "debito/credito",
        "credito/debito",
        "tipo lancamento",
        "tipo de lancamento",
    },
    "documento": {
        "documento",
        "numero documento",
        "nr documento",
        "n documento",
        "id",
        "identificador",
        "fitid",
        "doc",
    },
}
SINAIS_DEBITO = {"d", "db", "deb", "debito", "saida", "pagamento", "-"}
SINAIS_CREDITO = {"c", "cr", "cred", "credito", "entrada", "recebimento", "+"}


class CsvInvalidoError(Exception):
    pass


@dataclass(slots=True)
class ResultadoCsv:
    transacoes: list[TransacaoOfx]
    erros: list[tuple[int, str]] = field(default_factory=list)  # (linha no arquivo, motivo)
    total_linhas: int = 0  # linhas de dados lidas (válidas + com erro)


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", sem_acento).strip().lower()


def decodificar(conteudo: bytes) -> str:
    try:
        return conteudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        return conteudo.decode("latin-1")


def _separadores(linhas: list[str]) -> list[str]:
    """Separadores candidatos, do mais provável ao menos. A pontuação é só um palpite: pontuação
    dentro dos dados (vírgula decimal, vírgula na descrição) pode enganar, então quem decide é o
    cabeçalho reconhecido em ``parsear_csv``."""
    amostra = [linha for linha in linhas[:LINHAS_PROCURANDO_CABECALHO] if linha.strip()]
    pontos = {}
    for candidato in (";", "\t", ","):
        contagens = [linha.count(candidato) for linha in amostra]
        # O separador de verdade aparece em várias linhas; vírgula decimal aparece quase só nos valores.
        pontos[candidato] = sum(1 for c in contagens if c >= 1) * max(contagens, default=0)
    return sorted(pontos, key=lambda c: -pontos[c])


def _coluna(cabecalho: str) -> str | None:
    nome = _normalizar(cabecalho)
    for chave, apelidos in ALIASES.items():
        if nome in apelidos:
            return chave
    return None


def parsear_data(bruto: str) -> date:
    texto = bruto.strip().split(" ")[0].split("T")[0]
    for padrao, ordem in (
        (r"^(\d{4})-(\d{2})-(\d{2})$", "ymd"),
        (r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$", "dmy"),
        (r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2})$", "dmy2"),
    ):
        achado = re.match(padrao, texto)
        if not achado:
            continue
        a, b, c = (int(x) for x in achado.groups())
        try:
            if ordem == "ymd":
                return date(a, b, c)
            return date(c if ordem == "dmy" else 2000 + c, b, a)
        except ValueError:
            break
    raise ValueError(f"data inválida: {bruto!r}")


def parsear_valor(bruto: str) -> Decimal:
    """Devolve o valor com sinal: negativo para débito quando o próprio texto indica (-, parênteses, D)."""
    texto = bruto.strip().replace("R$", "").replace(" ", "").replace("\xa0", "")
    negativo = False
    if texto.startswith("(") and texto.endswith(")"):
        negativo, texto = True, texto[1:-1]
    sufixo = texto[-1:].upper()
    if sufixo in {"D", "C"} and len(texto) > 1:
        negativo = negativo or sufixo == "D"
        texto = texto[:-1]
    if texto.endswith("-"):
        negativo, texto = True, texto[:-1]
    if texto.startswith("-"):
        negativo, texto = True, texto[1:]
    elif texto.startswith("+"):
        texto = texto[1:]
    if not texto or not re.fullmatch(r"[\d.,]+", texto):
        raise ValueError(f"valor inválido: {bruto!r}")
    if "," in texto and "." in texto:
        decimal = "," if texto.rfind(",") > texto.rfind(".") else "."
    elif "," in texto:
        decimal = ","
    elif "." in texto:
        # "1.234" e "12.345.678" são milhares; "12.34" tem duas casas e é decimal.
        decimal = "" if re.fullmatch(r"\d{1,3}(\.\d{3})+", texto) else "."
    else:
        decimal = ""
    milhar = "." if decimal == "," else ","
    texto = texto.replace(milhar, "") if decimal else texto.replace(".", "").replace(",", "")
    if decimal == ",":
        texto = texto.replace(",", ".")
    try:
        valor = Decimal(texto)
    except InvalidOperation as exc:
        raise ValueError(f"valor inválido: {bruto!r}") from exc
    if valor.as_tuple().exponent < -2:  # type: ignore[operator]
        raise ValueError(f"valor com mais de duas casas decimais: {bruto!r}")
    return -valor if negativo else valor


def _identificador(data: date, valor: Decimal, descricao: str, documento: str, ocorrencia: int) -> str:
    chave = f"{data.isoformat()}|{valor}|{_normalizar(descricao)}|{documento.strip()}|{ocorrencia}"
    return "csv-" + hashlib.sha256(chave.encode()).hexdigest()[:32]


def _localizar_cabecalho(texto: str, linhas: list[str]) -> tuple[int, dict[str, int], list[list[str]]]:
    """Primeiro separador (em ordem de probabilidade) com o qual o cabeçalho é reconhecido."""
    for separador in _separadores(linhas):
        registros = list(csv.reader(io.StringIO(texto), delimiter=separador))
        for indice, registro in enumerate(registros[:LINHAS_PROCURANDO_CABECALHO]):
            mapa: dict[str, int] = {}
            for posicao, celula in enumerate(registro):
                chave = _coluna(celula)
                if chave and chave not in mapa:
                    mapa[chave] = posicao
            tem_valor = "valor" in mapa or "credito" in mapa or "debito" in mapa
            if "data" in mapa and tem_valor:
                return indice, mapa, registros
    raise CsvInvalidoError(
        "Não encontrei o cabeçalho do extrato. A primeira linha de dados precisa ter colunas como "
        "Data, Descrição (ou Histórico) e Valor (ou Crédito e Débito)."
    )


def parsear_csv(conteudo: bytes | str) -> ResultadoCsv:
    texto = decodificar(conteudo) if isinstance(conteudo, bytes) else conteudo
    linhas = texto.splitlines()
    if not any(linha.strip() for linha in linhas):
        raise CsvInvalidoError("O arquivo está vazio.")
    indice_cabecalho, colunas, registros = _localizar_cabecalho(texto, linhas)

    resultado = ResultadoCsv(transacoes=[])
    vistos: dict[str, int] = {}
    for indice in range(indice_cabecalho + 1, len(registros)):
        registro = registros[indice]
        if not any(celula.strip() for celula in registro):
            continue
        numero = indice + 1
        resultado.total_linhas += 1
        if resultado.total_linhas > MAXIMO_LINHAS:
            raise CsvInvalidoError(
                f"O arquivo tem mais de {MAXIMO_LINHAS} linhas. Divida o extrato em períodos menores."
            )

        def celula(chave: str, registro: list[str] = registro) -> str:
            posicao = colunas.get(chave)
            return registro[posicao].strip() if posicao is not None and posicao < len(registro) else ""

        try:
            data = parsear_data(celula("data"))
            if "valor" in colunas and celula("valor"):
                valor = parsear_valor(celula("valor"))
                tipo = _normalizar(celula("tipo"))
                if tipo in SINAIS_DEBITO and valor > 0:
                    valor = -valor
                elif tipo in SINAIS_CREDITO and valor < 0:
                    valor = -valor
            else:
                credito = parsear_valor(celula("credito")) if celula("credito") else Decimal(0)
                debito = parsear_valor(celula("debito")) if celula("debito") else Decimal(0)
                valor = abs(credito) - abs(debito)
            if valor == 0:
                raise ValueError("valor zero")
            valor = valor.quantize(Decimal("0.01"))  # 100, 100,0 e 100,00 geram o mesmo identificador
        except ValueError as exc:
            resultado.erros.append((numero, str(exc)))
            continue
        descricao = (celula("descricao") or "Sem descrição")[:255]
        documento = celula("documento")
        base = f"{data}|{valor}|{_normalizar(descricao)}|{documento}"
        ocorrencia = vistos.get(base, 0)
        vistos[base] = ocorrencia + 1
        resultado.transacoes.append(
            TransacaoOfx(
                fitid=_identificador(data, valor, descricao, documento, ocorrencia),
                data=data,
                valor=valor,
                tipo="credito" if valor > 0 else "debito",
                descricao=descricao,
            )
        )
    if not resultado.transacoes:
        motivo = (
            f" Primeiro problema, na linha {resultado.erros[0][0]}: {resultado.erros[0][1]}." if resultado.erros else ""
        )
        raise CsvInvalidoError("Nenhuma transação válida encontrada no arquivo." + motivo)
    return resultado
