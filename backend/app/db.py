"""Pool de conexões psycopg 3 e helpers para montar GeoJSON dentro do banco.

As consultas devolvem JSON pronto (json_build_object / json_agg), evitando
serialização geométrica em Python (ver ARQUITETURA.md, seção 3).
"""
import os

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://sbdg:sbdg@localhost:5432/sbdg")
FUSO = "America/Sao_Paulo"

# Fuso configurado na própria conexão (libpq -c TimeZone=...), sem SET em callback.
pool = ConnectionPool(
    conninfo=DATABASE_URL,
    min_size=1,
    max_size=10,
    open=False,  # aberto no lifespan do FastAPI
    kwargs={"row_factory": dict_row, "options": f"-c TimeZone={FUSO}"},
)

# Colunas da view vw_ocorrencia_detalhe que compõem as properties do contrato.
PROPS_OCORRENCIA = """o.id, o.tipo_id, o.tipo, o.gravidade, o.cor, o.data_hora, o.status,
       o.descricao, o.unidade_id, o.unidade, o.bairro, o.municipio, o.setor"""


def featurecollection_sql(subconsulta: str) -> str:
    """Envolve uma subconsulta em um FeatureCollection montado no banco.

    A subconsulta deve devolver a coluna `geom` JÁ em EPSG:4326; as demais
    colunas viram `properties` (to_jsonb(t) - 'geom').
    A coluna resultante chama-se `fc`.
    """
    return f"""
    SELECT json_build_object(
      'type', 'FeatureCollection',
      'features', COALESCE(json_agg(json_build_object(
          'type', 'Feature',
          'geometry', ST_AsGeoJSON(t.geom, 6)::json,
          'properties', to_jsonb(t) - 'geom'
      )), '[]'::json)
    ) AS fc
    FROM ({subconsulta}) t
    """


def feature_sql(subconsulta: str) -> str:
    """Igual a featurecollection_sql, mas para uma única Feature (coluna `f`).

    Sem linhas na subconsulta, o resultado é vazio (None no Python).
    """
    return f"""
    SELECT json_build_object(
      'type', 'Feature',
      'geometry', ST_AsGeoJSON(t.geom, 6)::json,
      'properties', to_jsonb(t) - 'geom'
    ) AS f
    FROM ({subconsulta}) t
    """


def json_unico(conn, sql: str, params=None):
    """Executa na conexão dada e devolve o primeiro valor da primeira linha."""
    row = conn.execute(sql, params).fetchone()
    if row is None:
        return None
    return next(iter(row.values()))


def fetch_json(sql: str, params=None):
    with pool.connection() as conn:
        return json_unico(conn, sql, params)


def fetch_all(sql: str, params=None) -> list[dict]:
    with pool.connection() as conn:
        return conn.execute(sql, params).fetchall()
