"""Referência assinada no ``Message-ID`` dos e-mails de cadência.

A caixa de entrada é uma só para todas as organizações, então o endereço do
remetente não diz a qual delas a resposta pertence. O programa de e-mail do
destinatário devolve o ``Message-ID`` original em ``In-Reply-To``/``References``;
a assinatura impede que um remetente forje a referência de outro escritório.
"""

import hashlib
import hmac
import re
import secrets
from email.utils import parseaddr

from app.settings import get_settings

_CONTEXTO_CHAVE = b"zeregistra:referencia-email:v1"
_PADRAO = re.compile(r"<cad\.(\d+)\.(\d+)\.([0-9a-f]{32})\.[0-9a-f]{16}@[^<>\s]+>")


def _assinar(chave_mestra: str, organizacao_id: int, lead_id: int) -> str:
    chave = hmac.new(chave_mestra.encode("utf-8"), _CONTEXTO_CHAVE, hashlib.sha256).digest()
    return hmac.new(chave, f"{organizacao_id}.{lead_id}".encode("ascii"), hashlib.sha256).hexdigest()[:32]


def gerar_message_id(organizacao_id: int, lead_id: int) -> str:
    """Um identificador novo a cada chamada: a RFC 5322 exige que seja único por mensagem."""
    settings = get_settings()
    endereco = parseaddr(settings.email_from_address)[1]
    dominio = endereco.rpartition("@")[2] or "zeregistra.local"
    assinatura = _assinar(settings.security_master_key, organizacao_id, lead_id)
    return f"<cad.{organizacao_id}.{lead_id}.{assinatura}.{secrets.token_hex(8)}@{dominio}>"


def ler_referencia(*cabecalhos: str) -> tuple[int, int] | None:
    """``(organizacao_id, lead_id)`` da primeira referência autêntica, na ordem dos cabeçalhos."""
    settings = get_settings()
    chaves = [c for c in (settings.security_master_key, settings.security_master_key_previous) if c]
    for cabecalho in cabecalhos:
        # References lista da mensagem mais antiga para a mais nova: a última é a respondida.
        for org_bruta, lead_bruto, assinatura in reversed(_PADRAO.findall(cabecalho or "")):
            organizacao_id, lead_id = int(org_bruta), int(lead_bruto)
            if any(hmac.compare_digest(assinatura, _assinar(c, organizacao_id, lead_id)) for c in chaves):
                return organizacao_id, lead_id
    return None
