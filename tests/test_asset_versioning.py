from pathlib import Path

from app.asset_versioning import hash_asset, versionar_html


def test_acrescenta_hash_mantendo_versao_manual(tmp_path: Path) -> None:
    (tmp_path / "a.css").write_text("body{}", encoding="utf-8")
    html = '<link href="/static/a.css?v=7" /><script src="/static/a.css?v=7"></script>'
    saida = versionar_html(html, tmp_path)
    h = hash_asset(tmp_path / "a.css")
    assert f"/static/a.css?v=7&h={h}" in saida
    assert saida.count("&h=") == 2


def test_hash_muda_quando_conteudo_muda(tmp_path: Path) -> None:
    arq = tmp_path / "a.js"
    arq.write_text("1", encoding="utf-8")
    antes = hash_asset(arq)
    arq.write_text("22", encoding="utf-8")
    assert hash_asset(arq) != antes


def test_ignora_inexistente_e_fora_da_pasta(tmp_path: Path) -> None:
    html = '<link href="/static/nao-existe.css?v=1"><script src="/static/../x.js?v=1">'
    assert versionar_html(html, tmp_path) == html
