#!/bin/sh
set -eu

# Verifica (somente leitura) se TODA tabela com coluna
# organizacao_id tem RLS ativo e forcado, e se a role da aplicacao nao
# ignora RLS (auditoria de seguranca de 13/10/2026, item 8).
# Saida 0 = tudo certo; 1 = ha tabelas sem RLS ou role insegura.
#
# Uso (na VPS):  ./docker/verificar-rls.sh
# A CI roda este mesmo script contra o banco recem-migrado; PSQL troca o
# comando de conexao (padrao: o container "db" do compose).
#
# TABELAS_GLOBAIS: excecoes deliberadas, sem RLS por desenho. Cada uma precisa
# de justificativa aqui -- nao adicione tabela so para o script passar.
#   feature_flags_eventos  telemetria de feature flags (flag, grupo, uso/erro,
#                          duracao). Gravada por sessao propria, sem contexto de
#                          tenant (app/feature_flags.py::registrar_evento_flag),
#                          e lida de forma agregada pelo painel tecnico, que so
#                          entrega os nomes das organizacoes ao superadmin.
#                          Com RLS, a gravacao falharia em silencio e o circuito
#                          de interrupcao automatica das flags perderia dados.
TABELAS_GLOBAIS="'feature_flags_eventos'"

cd "$(dirname "$0")/.."

SQL_TABELAS="
SELECT c.relname
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'organizacao_id' AND NOT a.attisdropped
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
  AND NOT (c.relrowsecurity AND c.relforcerowsecurity)
  AND c.relname NOT IN (${TABELAS_GLOBAIS})
ORDER BY 1;"
SQL_ROLE="SELECT rolname FROM pg_roles WHERE rolname = 'inpi_app' AND (rolsuper OR rolbypassrls);"

SQL_TOTAL="
SELECT count(*)
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'organizacao_id' AND NOT a.attisdropped
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p');"

PSQL="${PSQL:-docker compose exec -T db psql -U inpi -d inpi}"
# $PSQL sem aspas de proposito: e um comando com argumentos.
TOTAL="$($PSQL -At -c "$SQL_TOTAL")"
SEM_RLS="$($PSQL -At -c "$SQL_TABELAS")"
ROLE_RUIM="$($PSQL -At -c "$SQL_ROLE")"
STATUS=0
if [ "${TOTAL:-0}" -eq 0 ]; then
    echo "Nenhuma tabela com organizacao_id encontrada -- banco vazio ou errado." >&2
    STATUS=1
fi
if [ -n "$SEM_RLS" ]; then
    echo "TABELAS COM organizacao_id SEM RLS ativo+forcado (e fora da lista de excecoes):" >&2
    echo "$SEM_RLS" >&2
    STATUS=1
fi
if [ -n "$ROLE_RUIM" ]; then
    echo "A role inpi_app e superuser ou tem BYPASSRLS -- RLS inutil para a aplicacao." >&2
    STATUS=1
fi
[ "$STATUS" -eq 0 ] && echo "OK: todas as tabelas com organizacao_id tem RLS ativo e forcado (excecoes documentadas: ${TABELAS_GLOBAIS}); inpi_app nao ignora RLS."
exit "$STATUS"
