"""Apoio (tipos, municípios para selects) e estatísticas com FILTROS."""
from fastapi import APIRouter, Depends

from app.db import FUSO, fetch_all, fetch_json
from app.filtros import Filtros, clausula, clausula_municipio, filtros_query, juntar

router = APIRouter(prefix="/api", tags=["estatisticas"])


@router.get("/tipos")
def tipos():
    return fetch_all("SELECT id, nome, gravidade, cor FROM tipo_ocorrencia ORDER BY id")


@router.get("/municipios")
def municipios():
    return fetch_all("SELECT id, nome FROM municipio ORDER BY nome")


@router.get("/estatisticas/resumo")
def resumo(f: Filtros = Depends(filtros_query)):
    cond, p = juntar(clausula(f, "o"), clausula_municipio(f, "o.municipio_id"))
    sql = f"""
    -- CTE materializada: os FILTROS (view com LATERAL) são avaliados uma única vez
    WITH f AS MATERIALIZED (
        SELECT o.id, o.tipo, o.cor, o.status, o.municipio, o.data_hora
          FROM vw_ocorrencia_detalhe o
         WHERE {cond}
    )
    SELECT json_build_object(
      'total', (SELECT COUNT(*) FROM f),
      'por_status', (SELECT json_build_object(
          'aberta',         COUNT(*) FILTER (WHERE f.status = 'aberta'),
          'em_atendimento', COUNT(*) FILTER (WHERE f.status = 'em_atendimento'),
          'encerrada',      COUNT(*) FILTER (WHERE f.status = 'encerrada'))
          FROM f),
      'por_tipo', (SELECT COALESCE(json_agg(x ORDER BY x.total DESC, x.tipo), '[]'::json)
          FROM (SELECT f.tipo, f.cor, COUNT(*) AS total FROM f GROUP BY f.tipo, f.cor) x),
      -- 24 posições sempre: generate_series + LEFT JOIN preenche horas sem ocorrência com 0
      'por_hora', (SELECT json_agg(COALESCE(c.n, 0) ORDER BY hs.h)
          FROM generate_series(0, 23) AS hs(h)
          LEFT JOIN (SELECT EXTRACT(HOUR FROM f.data_hora AT TIME ZONE '{FUSO}')::int AS h,
                            COUNT(*) AS n
                       FROM f GROUP BY 1) c ON c.h = hs.h),
      'por_municipio', (SELECT COALESCE(json_agg(x), '[]'::json)
          FROM (SELECT f.municipio, COUNT(*) AS total
                  FROM f GROUP BY f.municipio
                 ORDER BY total DESC, f.municipio LIMIT 10) x)
    ) AS resumo
    """
    return fetch_json(sql, p)
