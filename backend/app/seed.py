"""Carga inicial do SBDG (executada antes do uvicorn: ``python -m app.seed``).

Lê os GeoJSON de DATA_DIR (padrão: <raiz do repo>/db/data) e faz toda a geometria
em SQL/PostGIS. Idempotente: se já houver municípios, imprime "Banco já populado" e sai com 0.

Variáveis de ambiente:
  DATABASE_URL     padrão postgresql://sbdg:sbdg@localhost:5432/sbdg
  DATA_DIR         diretório com municipios_rmbh.geojson, bairros_bh.geojson,
                   unidades_policiais.geojson (opcional)
  SEED_OCORRENCIAS total de ocorrências sintéticas (padrão 6000)
"""

import json
import math
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://sbdg:sbdg@localhost:5432/sbdg")
ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "db" / "data"))
SEED_OCORRENCIAS = int(os.environ.get("SEED_OCORRENCIAS", "6000"))
SEED_GEO = 20261214  # semente fixa de ST_GeneratePoints / ST_ClusterKMeans (determinismo)
RNG_SEED = 42        # semente do random em Python (atributos e hotspots)
TZ_BR = timezone(timedelta(hours=-3))  # America/Sao_Paulo: sem horário de verão desde 2019

# Centros dos hotspots (lat, lon)
HOTSPOTS = [
    ("Centro", -19.9191, -43.9386),
    ("Barreiro", -19.9766, -44.0263),
    ("Venda Nova", -19.8150, -43.9550),
    ("Savassi", -19.9385, -43.9343),
    ("Pampulha/São Francisco", -19.8620, -43.9610),
]
SIGMA_LAT = 0.00135  # ~150 m
SIGMA_LON = 0.00143  # ~150 m em lon a 20 °S

PESOS_TIPO = {
    "Furto": 25,
    "Roubo": 15,
    "Perturbação do sossego": 12,
    "Acidente de trânsito": 10,
    "Vandalismo": 8,
    "Furto de veículo": 8,
    "Lesão corporal": 8,
    "Violência doméstica": 6,
    "Tráfico de drogas": 6,
    "Homicídio": 2,
}

DESCRICOES = {
    "Furto": [
        "Subtração de pertences sem violência, registrada em via pública.",
        "Furto de objetos pessoais em estabelecimento comercial, sem suspeitos identificados.",
        "Furto em residência durante a ausência dos moradores.",
        "Subtração de celular de transeunte em área de grande movimento.",
    ],
    "Roubo": [
        "Roubo a transeunte com emprego de arma branca.",
        "Roubo de veículo com ameaça à vítima em semáforo.",
        "Roubo a estabelecimento comercial no período noturno.",
        "Abordagem e subtração de pertences com uso de força.",
    ],
    "Perturbação do sossego": [
        "Denúncia de som alto em período noturno.",
        "Festa com música em volume elevado, vizinhança incomodada.",
        "Barulho excessivo de estabelecimento comercial após o horário permitido.",
        "Reclamação de obra em horário não autorizado.",
    ],
    "Acidente de trânsito": [
        "Colisão entre dois veículos em cruzamento, sem vítimas graves.",
        "Atropelamento com lesões leves na faixa de pedestres.",
        "Acidente envolvendo motocicleta e automóvel, tráfego interrompido.",
        "Capotamento sem vítimas fatais, via liberada após remoção.",
    ],
    "Vandalismo": [
        "Depredação de mobiliário urbano em praça pública.",
        "Pichação e danos à fachada de imóvel comercial.",
        "Quebra de vidros de ponto de ônibus.",
        "Dano intencional a veículo estacionado.",
    ],
    "Furto de veículo": [
        "Veículo estacionado subtraído durante a madrugada.",
        "Furto de motocicleta sem sinais de arrombamento.",
        "Subtração de automóvel em estacionamento de shopping.",
        "Veículo furtado em via pública, registrado com número de chassi.",
    ],
    "Lesão corporal": [
        "Agressão física em via pública com lesões leves.",
        "Briga em bar com vítima encaminhada ao pronto-socorro.",
        "Lesão corporal decorrente de desentendimento entre vizinhos.",
        "Agressão com objeto contundente em evento noturno.",
    ],
    "Violência doméstica": [
        "Denúncia de agressão contra a companheira no ambiente doméstico.",
        "Ameaça e lesão corporal em residência, medida protetiva solicitada.",
        "Violência doméstica registrada por vizinho, vítima acolhida.",
        "Descumprimento de medida protetiva com nova ocorrência.",
    ],
    "Tráfico de drogas": [
        "Denúncia de comércio de drogas em ponto de venda conhecido.",
        "Apreensão de substâncias ilícitas durante patrulhamento.",
        "Movimentação suspeita de usuários em frente a imóvel abandonado.",
        "Flagrante de tráfico com apreensão de embalagens.",
    ],
    "Homicídio": [
        "Disparos de arma de fogo com vítima fatal em via pública.",
        "Morte violenta investigada pela polícia civil, local isolado.",
        "Homicídio em bar após desentendimento, autor em fuga.",
        "Vítima encontrada sem vida em terreno baldio.",
    ],
}

# Perfis horários (0..23): pico 18h–23h, vale 3h–6h
PERFIL_BASE = [3, 3, 2, 1, 1, 1, 2, 4, 5, 5, 5, 5, 5, 5, 5, 5, 6, 7, 9, 10, 10, 10, 9, 6]
RUSH = {7, 8, 9, 17, 18, 19}
NOTURNO = {18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4}


def log(msg):
    print(msg, flush=True)


def conectar():
    """Conecta, repetindo por até ~60 s enquanto o banco sobe."""
    fim = time.time() + 60
    while True:
        try:
            return psycopg.connect(DATABASE_URL, autocommit=True)
        except psycopg.OperationalError as e:
            if time.time() > fim:
                raise
            log(f"aguardando banco... ({e.__class__.__name__})")
            time.sleep(2)


def carregar(nome):
    caminho = DATA_DIR / nome
    with open(caminho, encoding="utf-8") as f:
        return json.load(f)["features"]


# ---------------------------------------------------------------------------
# 1. Municípios
# ---------------------------------------------------------------------------
def etapa_municipios(conn):
    feats = carregar("municipios_rmbh.geojson")
    with conn.transaction():
        with conn.cursor() as cur:
            for f in feats:
                cur.execute(
                    """
                    INSERT INTO municipio (cod_ibge, nome, geom)
                    VALUES (%s, %s,
                            ST_Multi(ST_CollectionExtract(
                                ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4674)), 3)))
                    """,
                    (f["properties"]["cod_ibge"], f["properties"]["nome"], json.dumps(f["geometry"])),
                )
    log(f"[1] municípios inseridos: {len(feats)}")


# ---------------------------------------------------------------------------
# 2. Bairros oficiais de BH (recortados ao município e sem sobreposição)
# ---------------------------------------------------------------------------
SQL_BAIRRO_BH = """
INSERT INTO bairro (nome, municipio_id, sintetico, geom)
SELECT %s::text, %s::int, FALSE, g.geom
  FROM (
    SELECT ST_Multi(ST_CollectionExtract(ST_MakeValid(s.recortado), 3)) AS geom
      FROM (
        SELECT CASE
                 WHEN EXISTS (SELECT 1 FROM bairro b WHERE b.municipio_id = %s::int)
                 THEN ST_Difference(r.rec,
                        (SELECT ST_Union(b.geom) FROM bairro b WHERE b.municipio_id = %s::int))
                 ELSE r.rec
               END AS recortado
          FROM (
            SELECT ST_MakeValid(ST_Intersection(
                     ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4674)), m.geom)) AS rec
              FROM municipio m
             WHERE m.id = %s::int
          ) r
      ) s
  ) g
 WHERE NOT ST_IsEmpty(g.geom)
   AND ST_Area(g.geom::geography) > 1
"""


def etapa_bairros_bh(conn):
    feats = carregar("bairros_bh.geojson")
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM municipio WHERE nome = 'Belo Horizonte'")
        bh_id = cur.fetchone()[0]
    inseridos = rejeitados = vazios = 0
    for f in feats:
        nome = f["properties"]["nome"]
        try:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(SQL_BAIRRO_BH, (nome, bh_id, bh_id, bh_id, json.dumps(f["geometry"]), bh_id))
                    if cur.rowcount == 0:
                        vazios += 1
                    else:
                        inseridos += 1
        except psycopg.Error as e:
            rejeitados += 1
            log(f"   rejeitado '{nome}': {str(e).splitlines()[0]}")
    log(f"[2] bairros de BH inseridos: {inseridos} (vazios/descartados: {vazios}, rejeitados pelo trigger: {rejeitados})")


# ---------------------------------------------------------------------------
# 3. Bairros sintéticos (Voronoi) nos outros municípios
# ---------------------------------------------------------------------------
SQL_SINTETICOS = """
INSERT INTO bairro (nome, municipio_id, sintetico, geom)
SELECT 'Bairro Sintético ' || lpad(x.n::text, 2, '0') || ' – ' || x.nome, x.id, TRUE, x.g
  FROM (
    SELECT f.id, f.nome, f.g,
           ROW_NUMBER() OVER (PARTITION BY f.id
                              ORDER BY ST_X(ST_PointOnSurface(f.g)), ST_Y(ST_PointOnSurface(f.g))) AS n
      FROM (
        SELECT c.id, c.nome,
               ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_Intersection(c.cel, c.geom)), 3)) AS g
          FROM (
            SELECT p.id, p.nome, p.geom, d.geom AS cel
              FROM (
                SELECT m.id, m.nome, m.geom,
                       ST_GeneratePoints(m.geom,
                         GREATEST(3, LEAST(40, round(ST_Area(m.geom::geography) / 1e7)::int)),
                         %s::int + m.id) AS pts
                  FROM municipio m
                 WHERE m.nome <> 'Belo Horizonte'
              ) p
              CROSS JOIN LATERAL ST_Dump(ST_VoronoiPolygons(p.pts, 0, p.geom)) AS d
          ) c
      ) f
     WHERE NOT ST_IsEmpty(f.g)
       AND ST_Area(f.g::geography) > 1
  ) x
 ORDER BY x.id, x.n
"""


def etapa_sinteticos(conn):
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(SQL_SINTETICOS, (SEED_GEO,))
            total = cur.rowcount
    log(f"[3] bairros sintéticos inseridos: {total}")


# ---------------------------------------------------------------------------
# 4. Áreas policiais sintéticas: batalhão > companhia > setor
# ---------------------------------------------------------------------------
def etapa_areas(conn):
    with conn.transaction():
        with conn.cursor() as cur:
            # bairros de BH (oficiais) agrupados em 9 companhias
            cur.execute("""
                CREATE TEMP TABLE tmp_bh_cl AS
                SELECT b.id AS bairro_id, b.geom,
                       ST_ClusterKMeans(ST_PointOnSurface(b.geom), 9) OVER () AS cid
                  FROM bairro b JOIN municipio m ON m.id = b.municipio_id
                 WHERE m.nome = 'Belo Horizonte' AND NOT b.sintetico
            """)
            # companhias: 9 de BH + 1 por município dos demais 33
            cur.execute("""
                CREATE TEMP TABLE tmp_cia AS
                SELECT row_number() OVER (ORDER BY x.grp, x.ord) AS cia_id, x.grp, x.ord, x.geom
                  FROM (
                    SELECT 0 AS grp, t.cid AS ord,
                           ST_Multi(ST_CollectionExtract(ST_MakeValid(
                               ST_UnaryUnion(ST_Collect(t.geom))), 3)) AS geom
                      FROM tmp_bh_cl t
                     GROUP BY t.cid
                    UNION ALL
                    SELECT 1 AS grp, m.id AS ord,
                           ST_Multi(ST_CollectionExtract(ST_MakeValid(
                               ST_UnaryUnion(ST_Collect(b.geom))), 3)) AS geom
                      FROM municipio m JOIN bairro b ON b.municipio_id = m.id
                     WHERE m.nome <> 'Belo Horizonte'
                     GROUP BY m.id
                  ) x
            """)
            # mapa bairro -> companhia
            cur.execute("""
                CREATE TEMP TABLE tmp_bairro_cia AS
                SELECT t.bairro_id, t.geom, c.cia_id
                  FROM tmp_bh_cl t JOIN tmp_cia c ON c.grp = 0 AND c.ord = t.cid
                UNION ALL
                SELECT b.id, b.geom, c.cia_id
                  FROM bairro b
                  JOIN municipio m ON m.id = b.municipio_id AND m.nome <> 'Belo Horizonte'
                  JOIN tmp_cia c ON c.grp = 1 AND c.ord = b.municipio_id
            """)
            # batalhões: 8 clusters de companhias
            cur.execute("""
                CREATE TEMP TABLE tmp_cia_cl AS
                SELECT cia_id, geom, ST_ClusterKMeans(ST_PointOnSurface(geom), 8) OVER () AS bcid
                  FROM tmp_cia
            """)
            cur.execute("""
                CREATE TEMP TABLE tmp_cia_bat AS
                SELECT cia_id, geom,
                       dense_rank() OVER (ORDER BY bcid) AS bat_num,
                       row_number() OVER (PARTITION BY bcid ORDER BY cia_id) AS seq_bat
                  FROM tmp_cia_cl
            """)
            cur.execute("""
                CREATE TEMP TABLE tmp_bat AS
                SELECT bat_num,
                       ST_Multi(ST_CollectionExtract(ST_MakeValid(
                           ST_UnaryUnion(ST_Collect(geom))), 3)) AS geom
                  FROM tmp_cia_bat
                 GROUP BY bat_num
            """)

            # --- inserções em ordem: batalhões, companhias, setores
            cur.execute("SELECT bat_num FROM tmp_bat ORDER BY bat_num")
            bat_nums = [r[0] for r in cur.fetchall()]
            bat_id = {}
            for n in bat_nums:
                cur.execute("""
                    INSERT INTO area_policial (nome, nivel, pai_id, geom)
                    SELECT %s, 'batalhao', NULL, geom FROM tmp_bat WHERE bat_num = %s
                    RETURNING id
                """, (f"{n}º BPM", n))
                bat_id[n] = cur.fetchone()[0]

            cur.execute("SELECT cia_id, bat_num, seq_bat FROM tmp_cia_bat ORDER BY cia_id")
            cias = cur.fetchall()
            cia_db = {}
            for cia_id, bat_num, seq in cias:
                cur.execute("""
                    INSERT INTO area_policial (nome, nivel, pai_id, geom)
                    SELECT %s, 'companhia', %s, geom FROM tmp_cia_bat WHERE cia_id = %s
                    RETURNING id
                """, (f"{seq}ª Cia – {bat_num}º BPM", bat_id[bat_num], cia_id))
                cia_db[cia_id] = cur.fetchone()[0]

            # setores: dentro de cada companhia, ceil(n/5) clusters de bairros
            cur.execute("SELECT cia_id, count(*) FROM tmp_bairro_cia GROUP BY cia_id ORDER BY cia_id")
            tamanhos = cur.fetchall()
            total_setores = 0
            for cia_id, n in tamanhos:
                k = max(1, math.ceil(n / 5))
                cur.execute("""
                    SELECT bairro_id,
                           ST_ClusterKMeans(ST_PointOnSurface(geom), %s::int) OVER () AS cid
                      FROM tmp_bairro_cia
                     WHERE cia_id = %s
                """, (k, cia_id))
                grupos = {}
                for bairro_id, cid in cur.fetchall():
                    grupos.setdefault(cid, []).append(bairro_id)
                for m, cid in enumerate(sorted(grupos), start=1):
                    cur.execute("""
                        INSERT INTO area_policial (nome, nivel, pai_id, geom)
                        SELECT %s, 'setor', %s,
                               ST_Multi(ST_CollectionExtract(ST_MakeValid(
                                   ST_UnaryUnion(ST_Collect(geom))), 3))
                          FROM tmp_bairro_cia
                         WHERE bairro_id = ANY(%s)
                        RETURNING id
                    """, (f"Setor {cia_id}.{m}", cia_db[cia_id], grupos[cid]))
                    cur.fetchone()
                    total_setores += 1

            cur.execute("SELECT count(*) FROM area_policial WHERE nivel = 'batalhao'")
            nb = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM area_policial WHERE nivel = 'companhia'")
            nc = cur.fetchone()[0]
    log(f"[4] áreas policiais: {nb} batalhões, {nc} companhias, {total_setores} setores")


# ---------------------------------------------------------------------------
# 5. Unidades policiais (OSM, se houver) + bases comunitárias sintéticas
# ---------------------------------------------------------------------------
def etapa_unidades(conn):
    caminho = DATA_DIR / "unidades_policiais.geojson"
    feats = []
    if caminho.exists():
        feats = carregar("unidades_policiais.geojson")
    if not feats:
        log("[5] unidades_policiais.geojson ausente ou vazio: pulando unidades OSM")
    else:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.executemany("""
                    INSERT INTO unidade_policial (nome, tipo, osm_id, geom)
                    SELECT %s, %s, %s, p.g
                      FROM (SELECT ST_SetSRID(ST_MakePoint(%s, %s), 4674) AS g) p
                     WHERE EXISTS (SELECT 1 FROM municipio m WHERE ST_Intersects(m.geom, p.g))
                    ON CONFLICT (osm_id) DO NOTHING
                """, [
                    (
                        f["properties"]["nome"],
                        f["properties"]["tipo"],
                        f["properties"]["osm_id"],
                        f["geometry"]["coordinates"][0],
                        f["geometry"]["coordinates"][1],
                    )
                    for f in feats
                ])
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM unidade_policial WHERE osm_id IS NOT NULL")
            log(f"[5] unidades OSM dentro da RMBH: {cur.fetchone()[0]} (de {len(feats)} lidas)")

    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO unidade_policial (nome, tipo, osm_id, geom)
                SELECT 'Base Comunitária – ' || a.nome, 'posto', NULL, ST_PointOnSurface(a.geom)
                  FROM area_policial a
                 WHERE a.nivel = 'companhia'
                   AND NOT EXISTS (
                         SELECT 1 FROM unidade_policial u WHERE ST_Intersects(a.geom, u.geom))
            """)
            log(f"[5] bases comunitárias sintéticas criadas: {cur.rowcount}")


# ---------------------------------------------------------------------------
# 6. Ocorrências sintéticas
# ---------------------------------------------------------------------------
def pontos_bairros(conn):
    """Pontos aleatórios dentro de cada bairro (ST_GeneratePoints), proporcionais à área."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT id, sintetico, ST_Area(geom::geography)
              FROM bairro
        """)
        linhas = cur.fetchall()
    bh = [(i, a) for i, s, a in linhas if not s]
    out = [(i, a) for i, s, a in linhas if s]
    n_base = SEED_OCORRENCIAS - round(0.08 * SEED_OCORRENCIAS)
    n_bh = round(0.7 * n_base)
    n_out = n_base - n_bh
    alvo = []
    for grupo, n_grupo in ((bh, n_bh), (out, n_out)):
        area_total = sum(a for _, a in grupo) or 1.0
        for i, a in grupo:
            k = round(n_grupo * a / area_total)
            if k > 0:
                alvo.append((i, k))
    if not alvo:
        return []
    with conn.cursor() as cur:
        cur.execute("""
            SELECT ST_X(d.geom), ST_Y(d.geom)
              FROM unnest(%s::int[], %s::int[]) AS t(id, k)
              JOIN bairro b ON b.id = t.id
             CROSS JOIN LATERAL ST_Dump(ST_GeneratePoints(b.geom, t.k, %s::int + b.id)) AS d
        """, ([i for i, _ in alvo], [k for _, k in alvo], SEED_GEO))
        return [(float(x), float(y)) for x, y in cur.fetchall()]


def gerar_ocorrencias(conn):
    rng = random.Random(RNG_SEED)
    tudo = []  # (lon, lat, origem)

    # hotspots: gaussiana em torno de centros fixos, descartando o que cair fora de BH
    n_hot_total = round(0.08 * SEED_OCORRENCIAS)
    por_centro = n_hot_total // len(HOTSPOTS)
    candidatos = []
    for idx, (_, clat, clon) in enumerate(HOTSPOTS):
        n = por_centro + (n_hot_total - por_centro * len(HOTSPOTS) if idx == 0 else 0)
        for _ in range(n):
            candidatos.append((clon + rng.gauss(0, SIGMA_LON), clat + rng.gauss(0, SIGMA_LAT)))
    with conn.cursor() as cur:
        cur.execute("""
            SELECT t.i
              FROM unnest(%s::float8[], %s::float8[]) WITH ORDINALITY AS t(lon, lat, i)
              JOIN municipio m ON m.nome = 'Belo Horizonte'
             WHERE ST_Intersects(m.geom, ST_SetSRID(ST_MakePoint(t.lon, t.lat), 4674))
        """, ([p[0] for p in candidatos], [p[1] for p in candidatos]))
        dentro = {r[0] for r in cur.fetchall()}
    hot_ok = [candidatos[i - 1] for i in sorted(dentro)]
    tudo.extend((x, y, "hotspot") for x, y in hot_ok)
    log(f"   hotspots: {len(hot_ok)} dentro de BH (de {len(candidatos)} gerados)")

    base = pontos_bairros(conn)
    tudo.extend((x, y, "base") for x, y in base)
    log(f"   pontos de base (bairros): {len(base)}")

    # atributos (Python, random.seed fixo)
    tipos_nomes = list(PESOS_TIPO.keys())
    pesos = [PESOS_TIPO[t] for t in tipos_nomes]
    with conn.cursor() as cur:
        cur.execute("SELECT nome, id FROM tipo_ocorrencia")
        tipo_id = dict(cur.fetchall())
    faltando = [t for t in tipos_nomes if t not in tipo_id]
    if faltando:
        raise SystemExit(f"tipos ausentes em tipo_ocorrencia: {faltando}")

    agora = datetime.now(TZ_BR)
    linhas = []
    for lon, lat, _origem in tudo:
        tipo = rng.choices(tipos_nomes, weights=pesos)[0]
        if tipo in ("Roubo", "Homicídio"):
            pesos_h = [3 if h in NOTURNO else 1 for h in range(24)]
        elif tipo == "Acidente de trânsito":
            pesos_h = [PERFIL_BASE[h] * (3 if h in RUSH else 1) for h in range(24)]
        else:
            pesos_h = PERFIL_BASE
        hora = rng.choices(range(24), weights=pesos_h)[0]
        dias = rng.randrange(365)
        dia = (agora - timedelta(days=dias)).date()
        dt = datetime(dia.year, dia.month, dia.day, hora, rng.randrange(60), rng.randrange(60), tzinfo=TZ_BR)
        if dt > agora:
            dt = agora - timedelta(hours=2)
        idade = (agora - dt).days
        r = rng.random()
        if idade > 30:
            status = "encerrada" if r < 0.90 else "em_atendimento"
        else:
            status = "aberta" if r < 0.40 else ("em_atendimento" if r < 0.75 else "encerrada")
        descricao = rng.choice(DESCRICOES[tipo])
        linhas.append((tipo_id[tipo], dt, status, descricao, lon, lat))

    with conn.transaction():
        with conn.cursor() as cur:
            cur.executemany("""
                INSERT INTO ocorrencia (tipo_id, data_hora, status, descricao, geom)
                VALUES (%s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4674))
            """, linhas)
    log(f"[6] ocorrências inseridas: {len(linhas)}")


def etapa_ocorrencias(conn):
    gerar_ocorrencias(conn)


def main():
    conn = conectar()
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('municipio') IS NOT NULL")
        if not cur.fetchone()[0]:
            log("esquema ausente: o init do banco (db/init) não rodou")
            return 1
        cur.execute("SELECT count(*) FROM municipio")
        if cur.fetchone()[0] > 0:
            log("Banco já populado")
            return 0

    # Transação externa: as transações das etapas viram SAVEPOINTs.
    # Se qualquer etapa falhar, nada fica gravado e a próxima subida
    # do container tenta a carga completa de novo.
    with conn.transaction():
        etapa_municipios(conn)
        etapa_bairros_bh(conn)
        etapa_sinteticos(conn)
        etapa_areas(conn)
        etapa_unidades(conn)
        etapa_ocorrencias(conn)

    with conn.cursor() as cur:
        cur.execute("ANALYZE")
    log("[7] ANALYZE concluído. Carga finalizada.")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
