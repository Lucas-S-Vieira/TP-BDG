"""Camadas (polígonos e pontos) como FeatureCollection, saída em EPSG:4326."""
from typing import Literal

from fastapi import APIRouter

from app.db import featurecollection_sql, fetch_json

router = APIRouter(prefix="/api/camadas", tags=["camadas"])


@router.get("/municipios")
def municipios():
    sql = featurecollection_sql("""
        SELECT m.id, m.cod_ibge, m.nome,
               ROUND((ST_Area(m.geom::geography) / 1e6)::numeric, 3) AS area_km2,
               -- ST_Intersects (índice GIST) + COUNT: ocorrências dentro do município
               (SELECT COUNT(*) FROM ocorrencia o WHERE ST_Intersects(m.geom, o.geom)) AS total_ocorrencias,
               -- ST_SimplifyPreserveTopology + ST_Transform para 4326 na saída
               ST_Transform(ST_SimplifyPreserveTopology(m.geom, 0.0001), 4326) AS geom
          FROM municipio m
         ORDER BY m.nome""")
    return fetch_json(sql)


@router.get("/bairros")
def bairros(municipio_id: int | None = None):
    where = "TRUE" if municipio_id is None else "v.municipio_id = %(mun)s"
    sql = featurecollection_sql(f"""
        SELECT v.id, v.nome, v.municipio_id, v.municipio, b.sintetico,
               v.area_km2, v.total, v.por_km2,
               -- vw_bairro_estatistica já usa ST_Contains + GROUP BY
               ST_Transform(ST_SimplifyPreserveTopology(v.geom, 0.0001), 4326) AS geom
          FROM vw_bairro_estatistica v
          JOIN bairro b ON b.id = v.id
         WHERE {where}
         ORDER BY v.id""")
    return fetch_json(sql, {"mun": municipio_id} if municipio_id is not None else None)


@router.get("/areas")
def areas(nivel: Literal["batalhao", "companhia", "setor"] | None = None):
    where = "TRUE" if nivel is None else "a.nivel = %(nivel)s"
    sql = featurecollection_sql(f"""
        SELECT a.id, a.nome, a.nivel, a.pai_id, p.nome AS pai_nome,
               ST_Transform(ST_SimplifyPreserveTopology(a.geom, 0.0001), 4326) AS geom
          FROM area_policial a
          LEFT JOIN area_policial p ON p.id = a.pai_id
         WHERE {where}
         ORDER BY a.nivel, a.nome""")
    return fetch_json(sql, {"nivel": nivel} if nivel is not None else None)


@router.get("/unidades")
def unidades():
    sql = featurecollection_sql("""
        SELECT u.id, u.nome, u.tipo, u.area_id, a.nome AS area_nome,
               ST_Transform(u.geom, 4326) AS geom
          FROM unidade_policial u
          LEFT JOIN area_policial a ON a.id = u.area_id
         ORDER BY u.nome""")
    return fetch_json(sql)
