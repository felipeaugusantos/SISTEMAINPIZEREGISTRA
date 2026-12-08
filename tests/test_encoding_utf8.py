"""Garante que o repositório não reintroduz mojibake (UTF-8 lido como cp1252)."""

import re
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
EXTENSOES = {".py", ".js", ".html", ".css", ".md"}
PADRAO = re.compile("Ã[ -¿]|â†|â€")
# Arquivos que contêm o padrão de propósito (mapa de reparo, este teste).
PERMITIDOS = {
    "app/web/static/admin-shell.js",
    "tests/test_encoding_utf8.py",
    "tests/test_relatorio_pdf.py",  # asserções negativas intencionais
    "tests/test_web.py",
}


def test_sem_mojibake_nos_arquivos_versionados():
    saida = subprocess.run(
        ["git", "ls-files"], cwd=RAIZ, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    achados = []
    for rel in saida:
        caminho = RAIZ / rel
        if caminho.suffix not in EXTENSOES or rel in PERMITIDOS or not caminho.is_file():
            continue
        for n, linha in enumerate(caminho.read_text(encoding="utf-8").splitlines(), 1):
            if PADRAO.search(linha):
                achados.append(f"{rel}:{n}")
    assert not achados, "Possível mojibake em: " + ", ".join(achados[:20])
