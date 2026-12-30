"""docker/verificar-rls.sh: nenhuma tabela por escritório pode ficar sem RLS forçado (#318).

Os primeiros testes trocam o psql por um dublê, para exercitar a decisão do
script sem banco. O último roda contra o PostgreSQL real.
"""

import os
import shutil
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

import asyncpg
import pytest

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = "docker/verificar-rls.sh"
ADMIN_DSN = os.getenv("TEST_ADMIN_DATABASE_URL", "postgresql://inpi:inpi@localhost:5432/inpi")

DUBLE_PSQL = """#!/bin/sh
for sql in "$@"; do :; done
case "$sql" in
    *pg_roles*) printf '%s' "$FAKE_ROLE_RUIM" ;;
    *count*) printf '%s' "$FAKE_TOTAL" ;;
    *) printf '%s' "$FAKE_SEM_RLS" ;;
esac
exit "${FAKE_SAIDA:-0}"
"""


def _rodar(env_extra: dict[str, str]) -> subprocess.CompletedProcess:
    sh = shutil.which("sh")
    if not sh:
        pytest.skip("sh indisponivel")
    return subprocess.run(
        [sh, SCRIPT], cwd=RAIZ, env={**os.environ, **env_extra}, capture_output=True, text=True, timeout=60
    )


def _com_duble(tmp_path: Path, **respostas: str) -> subprocess.CompletedProcess:
    duble = tmp_path / "psql-duble"
    duble.write_text(DUBLE_PSQL, encoding="utf-8", newline="\n")
    duble.chmod(0o755)
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "PSQL": "psql-duble",
        "FAKE_TOTAL": "40",
        "FAKE_SEM_RLS": "",
        "FAKE_ROLE_RUIM": "",
        **respostas,
    }
    return _rodar(env)


def test_passa_quando_todas_as_tabelas_tem_rls(tmp_path: Path) -> None:
    resultado = _com_duble(tmp_path)

    assert resultado.returncode == 0, resultado.stderr
    assert "OK" in resultado.stdout


def test_reprova_e_nomeia_a_tabela_sem_rls(tmp_path: Path) -> None:
    resultado = _com_duble(tmp_path, FAKE_SEM_RLS="tabela_nova")

    assert resultado.returncode == 1
    assert "tabela_nova" in resultado.stderr


def test_reprova_quando_a_role_da_aplicacao_ignora_rls(tmp_path: Path) -> None:
    resultado = _com_duble(tmp_path, FAKE_ROLE_RUIM="inpi_app")

    assert resultado.returncode == 1
    assert "BYPASSRLS" in resultado.stderr


def test_reprova_banco_sem_nenhuma_tabela_por_escritorio(tmp_path: Path) -> None:
    """Banco vazio (migração não rodou) não pode passar como "tudo certo"."""
    resultado = _com_duble(tmp_path, FAKE_TOTAL="0")

    assert resultado.returncode == 1
    assert "Nenhuma tabela" in resultado.stderr


def test_reprova_quando_a_consulta_falha(tmp_path: Path) -> None:
    resultado = _com_duble(tmp_path, FAKE_SAIDA="2")

    assert resultado.returncode != 0
    assert "OK" not in resultado.stdout


def test_ci_executa_o_script_contra_o_banco_migrado() -> None:
    ci = (RAIZ / ".github/workflows/ci.yml").read_text(encoding="utf-8")

    assert SCRIPT in ci
    assert ci.index("alembic upgrade head") < ci.index(SCRIPT)


@pytest.mark.asyncio
async def test_postgres_real_tabela_sem_rls_reprova() -> None:
    if not shutil.which("psql"):
        pytest.skip("psql indisponivel")
    try:
        conn = await asyncpg.connect(ADMIN_DSN)
    except (OSError, asyncpg.PostgresError) as exc:
        pytest.skip(f"PostgreSQL real indisponivel: {type(exc).__name__}")
    url = urlsplit(ADMIN_DSN)
    try:
        await conn.execute("CREATE TABLE zz_teste_sem_rls (organizacao_id integer)")
        resultado = _rodar(
            {
                "PSQL": "psql",
                "PGHOST": url.hostname or "localhost",
                "PGPORT": str(url.port or 5432),
                "PGUSER": unquote(url.username or ""),
                "PGPASSWORD": unquote(url.password or ""),
                "PGDATABASE": url.path.lstrip("/"),
            }
        )
    finally:
        await conn.execute("DROP TABLE IF EXISTS zz_teste_sem_rls")
        await conn.close()

    assert resultado.returncode == 1, resultado.stdout
    assert "zz_teste_sem_rls" in resultado.stderr
