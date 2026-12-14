"""Consultas espaciais: raio, polígono, KNN, ranking, coroplético, cobertura, hotspots."""
import json
import math

from fastapi import APIRouter, Depends, HTTPException, Query

from app.db import PROPS_OCORRENCIA, featurecollection_sql, fetch_json, json_unico, pool
from app.filtros import Filtros, clausula, clausula_municipio, filtros_query, juntar
from app.schemas import PoligonoConsulta

router = APIRouter(prefix="/api/consultas", tags=["consultas"])


def _erro(mensagem: str) -> HTTPException:
    return HTTPException(status_code=422, detail=mensagem)


def _normalizar_anel(anel) -> list[list[float]]:
    """Valida um anel GeoJSON (posições finitas em lon/lat) e fecha o anel se estiver aberto."""
    if not isinstance(anel, list):
        raise _erro("geometry: anel do polígono deve ser uma lista de posições")
    pontos: list[list[float]] = []
    for pos in anel:
        if (not isinstance(pos, list) or len(pos) < 2
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in pos)):
            raise _erro("geometry: cada posição deve ser [lon, lat]")
        lon, lat = float(pos[0]), float(pos[1])
        if not (math.isfinite(lon) and math.isfinite(lat)):
            raise _erro("geometry: coordenadas devem ser números finitos")
        if not -180 <= lon <= 180 or not -90 <= lat <= 90:
            raise _erro("geometry: coordenadas fora da faixa (lon -180..180, lat -90..90)")
        pontos.append([lon, lat])
    if len(pontos) >= 2 and pontos[0] != pontos[-1]:
        pontos.append(list(pontos[0]))  # anel aberto: fecha
    if len(pontos) < 4:
        raise _erro("geometry: cada anel precisa de ao menos 3 posições distintas")
    return pontos


def _normalizar_geometria(geom: dict) -> dict:
    """Valida a estrutura do Polygon/MultiPolygon recebido e devolve um GeoJSON com anéis fechados."""
    tipo = geom.get("type")
    if tipo not in ("Polygon", "MultiPolygon"):
        raise _erro("geometry deve ser um Polygon ou MultiPolygon GeoJSON")
    coords = geom.get("coordinates")
    if not isinstance(coords, list) or not coords:
        raise _erro("geometry: coordinates ausente ou inválido")
    poligonos = [coords] if tipo == "Polygon" else coords
    saida = []
    for poligono in poligonos:
        if not isinstance(poligono, list) or not poligono:
            raise _erro("geometry: polígono sem anéis")
        saida.append([_normalizar_anel(anel) for anel in poligono])
    return {"type": tipo, "coordinates": saida[0] if tipo == "Polygon" else saida}



@router.get("/raio")
def raio(
    lat: float = Query(..., ge=-90, le=90, allow_inf_nan=False),
    lon: float = Query(..., ge=-180, le=180, allow_inf_nan=False),
    metros: float = Query(..., gt=0, allow_inf_nan=False),
    f: Filtros = Depends(filtros_query),
):
    cond, p = juntar(clausula(f, "o"), clausula_municipio(f, "o.municipio_id"))
    p.update(lat=lat, lon=lon, metros=metros)
    sql = featurecollection_sql(f"""
        SELECT {PROPS_OCORRENCIA},
               -- ST_Distance em geography: distância em metros sobre o elipsoide
               ROUND(ST_Distance(o.geom::geography, c.geog)::numeric, 1) AS distancia_m,
               ST_Transform(o.geom, 4326) AS geom
          FROM vw_ocorrencia_detalhe o
          CROSS JOIN (SELECT ST_Transform(ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326), 4674)::geography AS geog) c
         -- ST_DWithin em geography: raio real em metros
         WHERE ST_DWithin(o.geom::geography, c.geog, %(metros)s)
           AND {cond}
         ORDER BY distancia_m""")
    return fetch_json(sql, p)


@router.post("/poligono")
def poligono(corpo: PoligonoConsulta):
    geom = _normalizar_geometria(corpo.geometry)
    f = Filtros.criar(
        tipo=corpo.tipo,
        status=corpo.status,
        de=corpo.de,
        ate=corpo.ate,
        hora_de=corpo.hora_de,
        hora_ate=corpo.hora_ate,
        municipio_id=corpo.municipio_id,
    )
    cond, p = juntar(clausula(f, "o"), clausula_municipio(f, "o.municipio_id"))

    with pool.connection() as conn:
        # ST_MakeValid conserta auto-interseção etc.; ST_CollectionExtract(…, 3) mantém só polígonos.
        reparado = json_unico(conn, """
            SELECT CASE WHEN ST_IsEmpty(g) OR ST_Area(g) = 0 THEN NULL ELSE ST_AsGeoJSON(g) END
              FROM (SELECT ST_CollectionExtract(
                             ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(%(geom)s::text), 4326)), 3) AS g) t""",
                              {"geom": json.dumps(geom)})
    if reparado is None:
        raise _erro("geometry: polígono degenerado (sem área)")
    p["geom"] = reparado

    # ST_Within: ocorrência estritamente dentro do polígono desenhado (4326 -> 4674)
    alvo = f"""
        FROM vw_ocorrencia_detalhe o
       WHERE ST_Within(o.geom,
                       ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%(geom)s::text), 4326), 4674))
         AND {cond}"""
    sql_fc = featurecollection_sql(f"SELECT {PROPS_OCORRENCIA}, ST_Transform(o.geom, 4326) AS geom {alvo}")
    sql_resumo = f"""
        WITH alvo AS MATERIALIZED (SELECT o.tipo, o.cor {alvo})
        SELECT json_build_object(
          'total', (SELECT COUNT(*) FROM alvo),
          -- ST_Area em geography: área do polígono desenhado em km2
          -- geography falha ("Antipodal edge") em polígonos continentais; acima de 90 graus de extensão
          -- a área vem da projeção de área igual EPSG:6933.
          'area_km2', ROUND((CASE WHEN ST_XMax(g.g) - ST_XMin(g.g) > 90 OR ST_YMax(g.g) - ST_YMin(g.g) > 90
                                  THEN ST_Area(ST_Transform(g.g, 6933))
                                  ELSE ST_Area(g.g::geography) END / 1e6)::numeric, 3),
          'por_tipo', (SELECT COALESCE(json_agg(x ORDER BY x.total DESC, x.tipo), '[]'::json)
                         FROM (SELECT tipo, cor, COUNT(*) AS total FROM alvo GROUP BY tipo, cor) x)
        ) AS resumo
          FROM (SELECT ST_SetSRID(ST_GeomFromGeoJSON(%(geom)s::text), 4326) AS g) g"""

    with pool.connection() as conn:
        fc = json_unico(conn, sql_fc, p)
        fc["resumo"] = json_unico(conn, sql_resumo, p)
    return fc


@router.get("/unidade-proxima")
def unidade_proxima(
    ocorrencia_id: int | None = None,
    lat: float | None = Query(None, ge=-90, le=90, allow_inf_nan=False),
    lon: float | None = Query(None, ge=-180, le=180, allow_inf_nan=False),
):
    if ocorrencia_id is not None:
        ponto = "SELECT o.geom FROM ocorrencia o WHERE o.id = %(oid)s"
        p = {"oid": ocorrencia_id}
    elif lat is not None and lon is not None:
        ponto = "SELECT ST_Transform(ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326), 4674) AS geom"
        p = {"lat": lat, "lon": lon}
    else:
        raise HTTPException(status_code=422, detail="Informe ocorrencia_id ou lat e lon")

    # Vizinho mais próximo por KNN: ORDER BY <-> com LIMIT 1 usa o índice GIST.
    # A distância reportada é geodésica (ST_Distance em geography).
    sql = f"""
        WITH p AS ({ponto}),
        near AS (
            SELECT u.id, u.nome, u.tipo, u.area_id, u.geom
              FROM unidade_policial u, p
             ORDER BY u.geom <-> p.geom
             LIMIT 1
        )
        SELECT json_build_object(
          'type', 'FeatureCollection',
          'features', json_build_array(
            json_build_object(
              'type', 'Feature',
              'geometry', ST_AsGeoJSON(ST_Transform(n.geom, 4326), 6)::json,
              'properties', json_build_object(
                  'id', n.id, 'nome', n.nome, 'tipo', n.tipo, 'area_id', n.area_id,
                  'area_nome', a.nome, 'papel', 'unidade',
                  'distancia_m', ROUND(ST_Distance(n.geom::geography, p.geom::geography)::numeric, 1))),
            json_build_object(
              'type', 'Feature',
              -- ST_MakeLine: ligação ocorrência -> unidade
              'geometry', ST_AsGeoJSON(ST_Transform(ST_MakeLine(p.geom, n.geom), 4326), 6)::json,
              'properties', json_build_object(
                  'papel', 'ligacao',
                  'distancia_m', ROUND(ST_Distance(n.geom::geography, p.geom::geography)::numeric, 1)))
          )
        ) AS fc
          FROM near n
         CROSS JOIN p
          LEFT JOIN area_policial a ON a.id = n.area_id"""
    feature_collection = fetch_json(sql, p)
    if feature_collection is None:
        raise HTTPException(status_code=404, detail="Ocorrência não encontrada ou sem unidades cadastradas")
    return feature_collection


@router.get("/ranking-bairros")
def ranking_bairros(
    f: Filtros = Depends(filtros_query),
    limite: int = Query(20, ge=1, le=500),
):
    cond_o, p = clausula(f, "o")
    cond_b, p_b = clausula_municipio(f, "b.municipio_id")
    p.update(p_b)
    p["limite"] = limite
    # Agrega ocorrências por bairro (ST_Contains) uma única vez; depois ordena.
    sql = f"""
        WITH c AS (
            SELECT b.id AS bairro_id, COUNT(*) AS total
              FROM ocorrencia o
              -- ST_Contains: ponto da ocorrência dentro do polígono do bairro
              JOIN bairro b ON ST_Contains(b.geom, o.geom)
             WHERE {cond_o}
             GROUP BY b.id
        )
        SELECT COALESCE(json_agg(t), '[]'::json) AS lista FROM (
            SELECT b.id AS bairro_id, b.nome AS bairro, m.nome AS municipio, c.total,
                   ROUND((ST_Area(b.geom::geography) / 1e6)::numeric, 3) AS area_km2,
                   ROUND((c.total / NULLIF(ST_Area(b.geom::geography) / 1e6, 0))::numeric, 2) AS por_km2
              FROM bairro b
              JOIN municipio m ON m.id = b.municipio_id
              JOIN c ON c.bairro_id = b.id
             WHERE {cond_b}
             ORDER BY c.total DESC, b.nome
             LIMIT %(limite)s
        ) t"""
    return fetch_json(sql, p)


@router.get("/coropletico")
def coropletico(f: Filtros = Depends(filtros_query)):
    cond_o, p = clausula(f, "o")
    cond_b, p_b = clausula_municipio(f, "b.municipio_id")
    p.update(p_b)
    # Contagem filtrada por bairro (ST_Contains) agregada antes do join; municipio_id restringe os bairros.
    sql = featurecollection_sql(f"""
        WITH c AS (
            SELECT b.id AS bairro_id, COUNT(*) AS total
              FROM ocorrencia o
              JOIN bairro b ON ST_Contains(b.geom, o.geom)
             WHERE {cond_o}
             GROUP BY b.id
        )
        SELECT b.id, b.nome, b.municipio_id, m.nome AS municipio,
               ROUND((ST_Area(b.geom::geography) / 1e6)::numeric, 3) AS area_km2,
               COALESCE(c.total, 0) AS total,
               ROUND((COALESCE(c.total, 0) / NULLIF(ST_Area(b.geom::geography) / 1e6, 0))::numeric, 2) AS por_km2,
               ST_Transform(ST_SimplifyPreserveTopology(b.geom, 0.0001), 4326) AS geom
          FROM bairro b
          JOIN municipio m ON m.id = b.municipio_id
          LEFT JOIN c ON c.bairro_id = b.id
         WHERE {cond_b}
         ORDER BY b.id""")
    return fetch_json(sql, p)


@router.get("/cobertura")
def cobertura(metros: float = Query(2000, gt=0, allow_inf_nan=False)):
    # Buffers e união em 31983 (UTM 23S, metros); saída convertida para 4326.
    sql = featurecollection_sql("""
        WITH cob AS (
            SELECT ST_Union(ST_Buffer(ST_Transform(u.geom, 31983), %(metros)s)) AS g
              FROM unidade_policial u
        ),
        rmbh AS (
            SELECT ST_Union(ST_Transform(m.geom, 31983)) AS g FROM municipio m
        )
        SELECT %(metros)s AS metros,
               ROUND((ST_Area(cob.g) / 1e6)::numeric, 3) AS area_km2,
               -- ST_Intersection: parte da cobertura que cai dentro da RMBH
               ROUND((ST_Area(ST_Intersection(cob.g, rmbh.g)) / NULLIF(ST_Area(rmbh.g), 0) * 100)::numeric, 2) AS pct_area_rmbh,
               ST_Transform(ST_Multi(cob.g), 4326) AS geom
          FROM cob CROSS JOIN rmbh""")
    return fetch_json(sql, {"metros": metros})


@router.get("/fora-cobertura")
def fora_cobertura(
    metros: float = Query(2000, gt=0, allow_inf_nan=False),
    f: Filtros = Depends(filtros_query),
):
    cond, p = juntar(clausula(f, "o"), clausula_municipio(f, "o.municipio_id"))
    p["metros"] = metros
    # Ocorrências sem nenhuma unidade a menos de `metros` (NOT EXISTS + ST_DWithin em geography).
    sem_unidade = """NOT EXISTS (
        SELECT 1 FROM unidade_policial u
         WHERE ST_DWithin(u.geom::geography, o.geom::geography, %(metros)s))"""
    sql_fc = featurecollection_sql(f"""
        SELECT {PROPS_OCORRENCIA}, ST_Transform(o.geom, 4326) AS geom
          FROM vw_ocorrencia_detalhe o
         WHERE {sem_unidade} AND {cond}""")
    # A view faz 3 joins espaciais por linha; sem filtro de município (única coluna que só a view tem)
    # a contagem usa a tabela base.
    origem = "ocorrencia" if f.municipio_id is None else "vw_ocorrencia_detalhe"
    sql_res = f"""
        SELECT COUNT(*) AS base,
               COUNT(*) FILTER (WHERE {sem_unidade}) AS fora
          FROM {origem} o
         WHERE {cond}"""
    with pool.connection() as conn:
        fc = json_unico(conn, sql_fc, p)
        res = conn.execute(sql_res, p).fetchone()
    base, fora = res["base"], res["fora"]
    fc["resumo"] = {"total": fora, "pct": round(fora * 100 / base, 2) if base else 0.0}
    return fc


@router.get("/hotspots")
def hotspots(
    eps: float = Query(300, gt=0, allow_inf_nan=False),
    minpts: int = Query(15, ge=1),
    f: Filtros = Depends(filtros_query),
):
    cond, p = juntar(clausula(f, "o"), clausula_municipio(f, "o.municipio_id"))
    p.update(eps=eps, minpts=minpts)
    # DBSCAN em 31983 (metros). Parâmetros posicionais: (geom, eps, minpoints).
    sql = featurecollection_sql(f"""
        WITH pontos AS (
            SELECT o.id, o.tipo, ST_Transform(o.geom, 31983) AS g
              FROM vw_ocorrencia_detalhe o
             WHERE {cond}
        ),
        agrupados AS (
            -- ST_ClusterDBSCAN (função de janela): cluster_id NULL = ruído
            SELECT q.tipo, q.g,
                   ST_ClusterDBSCAN(q.g, %(eps)s, %(minpts)s) OVER () AS cluster_id
              FROM pontos q
        ),
        clusters AS (
            SELECT a.cluster_id,
                   COUNT(*) AS total,
                   mode() WITHIN GROUP (ORDER BY a.tipo) AS tipo_predominante,
                   -- ST_ConvexHull(ST_Collect(...)) por cluster
                   ST_ConvexHull(ST_Collect(a.g)) AS casco
              FROM agrupados a
             WHERE a.cluster_id IS NOT NULL
             GROUP BY a.cluster_id
        )
        SELECT c.cluster_id, c.total, c.tipo_predominante,
               -- casco degenerado (ponto/linha) recebe 50 m de buffer para virar polígono
               ST_Transform(
                 CASE WHEN ST_GeometryType(c.casco) = 'ST_Polygon' THEN c.casco
                      ELSE ST_Buffer(c.casco, 50) END, 4326) AS geom
          FROM clusters c
         ORDER BY c.total DESC""")
    return fetch_json(sql, p)
