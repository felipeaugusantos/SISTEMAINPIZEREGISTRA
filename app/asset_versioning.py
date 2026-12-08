"""Versionamento automatico dos assets estaticos servidos nas paginas HTML.

As paginas em ``app/web`` referenciam ``/static/x.css?v=N`` com um numero de
versao manual. Esquecer de incrementa-lo deixa navegadores com cache servindo
CSS/JS antigos (por exemplo, sem os tokens ``--zr-*``). Aqui acrescentamos ao
link um hash do conteudo (``?v=N&h=<hash>``): o ``?v=N`` continua intacto e o
``h`` muda sozinho sempre que o arquivo muda.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from pathlib import Path

from fastapi.responses import HTMLResponse

_PADRAO = re.compile(r"(/static/(?P<nome>[A-Za-z0-9_./-]+\.(?:css|js)))\?v=(?P<v>[A-Za-z0-9_.-]+)(?![A-Za-z0-9_.&-])")
_cache_hash: dict[Path, tuple[int, int, str]] = {}


def hash_asset(caminho: Path) -> str | None:
    """Hash curto do conteudo do arquivo, memoizado por mtime e tamanho."""
    try:
        info = caminho.stat()
    except OSError:
        return None
    chave = (info.st_mtime_ns, info.st_size)
    em_cache = _cache_hash.get(caminho)
    if em_cache and em_cache[:2] == chave:
        return em_cache[2]
    digest = hashlib.sha256(caminho.read_bytes()).hexdigest()[:10]
    _cache_hash[caminho] = (*chave, digest)
    return digest


def versionar_html(html: str, static_dir: Path) -> str:
    """Acrescenta ``&h=<hash>`` aos links ``/static/*.css|js?v=N`` do HTML."""
    raiz = static_dir.resolve()

    def trocar(m: re.Match[str]) -> str:
        alvo = (raiz / m.group("nome")).resolve()
        if raiz not in alvo.parents:
            return m.group(0)
        h = hash_asset(alvo)
        if h is None:
            return m.group(0)
        return f"{m.group(1)}?v={m.group('v')}&h={h}"

    return _PADRAO.sub(trocar, html)


def pagina_html(
    caminho: Path,
    static_dir: Path,
    headers: dict[str, str] | None = None,
    *,
    renderizar: Callable[[str], str] | None = None,
) -> HTMLResponse:
    """Le a pagina, versiona os assets e responde com revalidacao obrigatoria."""
    # O hash dos assets e memoizado por mtime, entao reprocessar o HTML a cada
    # requisicao e barato e reflete qualquer alteracao de pagina ou asset.
    html = caminho.read_text(encoding="utf-8")
    if renderizar is not None:
        html = renderizar(html)
    html = versionar_html(html, static_dir)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache", **(headers or {})})
