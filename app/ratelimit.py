import json
import logging
import secrets
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from app.proxy import cliente_ip
from app.settings import get_settings

# Circuit breaker compartilhado: se o Redis falhar, para de tentar por um intervalo
# curto e usa a memória local, evitando pagar timeout em toda requisição.
logger = logging.getLogger("ze_registra.ratelimit")
_COOLDOWN_REDIS_SEGUNDOS = 30.0
_redis_indisponivel_ate = 0.0
_cliente_redis = None


def _obter_cliente_redis():
    global _cliente_redis
    if _cliente_redis is None:
        import redis  # importado sob demanda; só necessário quando habilitado

        _cliente_redis = redis.Redis.from_url(
            get_settings().redis_url,
            socket_connect_timeout=0.2,
            socket_timeout=0.2,
            decode_responses=True,
        )
    return _cliente_redis


# Auditoria externa A08: limpeza, contagem, decisão, inserção e TTL numa única operação atômica.
# Antes eram dois pipelines separados: duas requisições simultâneas observavam a mesma vaga e as
# duas eram aceitas. Devolve {1, ""} se admitiu ou {0, "<score do mais antigo>"} se estourou.
_LUA_LIMITE_JANELA = """
local chave = KEYS[1]
local agora = tonumber(ARGV[1])
local janela = tonumber(ARGV[2])
local limite = tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', chave, 0, agora - janela)
if redis.call('ZCARD', chave) >= limite then
  local antigo = redis.call('ZRANGE', chave, 0, 0, 'WITHSCORES')
  return {0, antigo[2] or ''}
end
redis.call('ZADD', chave, agora, ARGV[4])
redis.call('EXPIRE', chave, math.ceil(janela) + 1)
return {1, ''}
"""

_TODAS_INSTANCIAS: list["RateLimiter"] = []


def limpar_todos() -> None:
    """Achado FASE5/FASE6 da auditoria: a suíte de testes inteira
    compartilha o mesmo contador em memória de app.auth._limitar_acoes
    (chave só por usuario.id, sem isolamento por teste) -- ao rodar todos os
    testes juntos, uma sequência longa de requisições mutantes com o mesmo
    usuário de teste podia estourar o limite e fazer testes tardios, sem
    nenhuma relação com o que estava sendo testado, falharem com 429. Usado
    por um fixture autouse em tests/conftest.py, nunca em código de produção."""
    for instancia in _TODAS_INSTANCIAS:
        instancia.limpar()


class RateLimiter:
    """Limitador de taxa por chave com janela deslizante.

    Usa Redis (sorted set) quando RATELIMIT_REDIS_ENABLED está ativo, permitindo
    múltiplos workers/instâncias compartilharem o mesmo limite. Se o Redis estiver
    indisponível, degrada de forma transparente para uma janela em memória local.
    """

    def __init__(
        self,
        limite: int,
        janela_segundos: float,
        *,
        escopo: str = "geral",
        maximo_chaves: int = 20_000,
        sensivel: bool = False,
    ) -> None:
        # Auditoria A10: ``sensivel`` marca limitadores de autenticação/recuperação. Com o Redis fora, o
        # contador local vale por processo e zera a cada reinício; por isso, nesses limitadores o teto
        # degradado é a metade do normal (mínimo 1), em vez de afrouxar a proteção contra força bruta.
        self.sensivel = sensivel
        self.limite = limite
        self.janela = janela_segundos
        self.escopo = escopo
        self.maximo_chaves = maximo_chaves
        self._acessos: dict[str, deque[float]] = defaultdict(deque)
        _TODAS_INSTANCIAS.append(self)

    def _cliente(self, request: Request) -> str:
        return cliente_ip(request)

    def __call__(self, request: Request) -> None:
        self.aplicar(f"{request.url.path}:{self._cliente(request)}")

    def _excedido(self, espera: int) -> HTTPException:
        return HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Muitas solicitações. Tente novamente em instantes.",
            headers={"Retry-After": str(espera)},
        )

    def aplicar(self, chave: str) -> None:
        """Registra uma tentativa para uma chave definida pelo chamador."""
        chave_escopo = f"{self.escopo}:{chave}"
        usa_redis = get_settings().ratelimit_redis_enabled
        if usa_redis and time.monotonic() >= _redis_indisponivel_ate:
            try:
                self._aplicar_redis(chave_escopo)
                return
            except HTTPException:
                raise
            except Exception:
                logger.warning("Rate limit: Redis indisponível; circuito aberto (modo degradado)", exc_info=True)
                _abrir_circuito()
        # Redis habilitado mas indisponível (circuito aberto): modo degradado.
        self._aplicar_memoria(chave_escopo, degradado=usa_redis)

    def _aplicar_redis(self, chave_escopo: str) -> None:
        cliente = _obter_cliente_redis()
        chave = f"ratelimit:{chave_escopo}"
        agora = time.time()
        admitido, mais_antigo = cliente.eval(
            _LUA_LIMITE_JANELA, 1, chave, agora, self.janela, self.limite, f"{agora}:{secrets.token_hex(6)}"
        )
        if not int(admitido):
            espera = 1
            if mais_antigo not in ("", b"", None):
                espera = max(1, int(self.janela - (agora - float(mais_antigo))) + 1)
            raise self._excedido(espera)

    def _aplicar_memoria(self, chave_escopo: str, *, degradado: bool = False) -> None:
        agora = time.monotonic()
        registros = self._acessos[chave_escopo]
        while registros and agora - registros[0] > self.janela:
            registros.popleft()
        limite = max(1, self.limite // 2) if degradado and self.sensivel else self.limite
        if len(registros) >= limite:
            espera = max(1, int(self.janela - (agora - registros[0])) + 1)
            raise self._excedido(espera)
        registros.append(agora)
        if len(self._acessos) > self.maximo_chaves:
            expiradas = [
                item for item, acessos in self._acessos.items() if not acessos or agora - acessos[-1] > self.janela
            ]
            for item in expiradas:
                self._acessos.pop(item, None)

    def limpar(self) -> None:
        self._acessos.clear()


def _abrir_circuito() -> None:
    global _redis_indisponivel_ate
    # Auditoria A10: a degradação precisa ser visível. Registra uma vez por abertura de circuito (não
    # a cada requisição durante o cooldown), com um evento fixo que a observabilidade pode alertar.
    if time.monotonic() >= _redis_indisponivel_ate:
        logger.error(json.dumps({"event": "RATELIMIT_REDIS_DEGRADADO", "cooldown_s": _COOLDOWN_REDIS_SEGUNDOS}))
    _redis_indisponivel_ate = time.monotonic() + _COOLDOWN_REDIS_SEGUNDOS
