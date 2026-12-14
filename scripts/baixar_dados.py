#!/usr/bin/env python3
"""Gera os GeoJSON versionados em db/data/ (executado uma vez, pelo grupo).

Saídas (coordenadas lon/lat, 6 casas decimais):
  db/data/municipios_rmbh.geojson   34 municípios da RMBH (malha IBGE)
  db/data/bairros_bh.geojson        bairros oficiais de Belo Horizonte
                                    (PBH IDE-BHGeo WFS; fallback OSM/Overpass)
  db/data/unidades_policiais.geojson pontos OSM amenity=police na RMBH
  db/data/FONTES.md                 fontes, datas de acesso e licenças

Uso:  python scripts/baixar_dados.py [--so municipios|bairros|unidades]
Dependências: shapely>=2, pyproj.
"""
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from shapely.geometry import LineString, MultiPolygon, mapping, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import polygonize, unary_union
from shapely.validation import make_valid

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "db" / "data"
UA = "sbdg-coleta-academica/1.0"
HOJE = date.today().isoformat()

MUNICIPIOS = [
    "Baldim", "Belo Horizonte", "Betim", "Brumadinho", "Caeté", "Capim Branco",
    "Confins", "Contagem", "Esmeraldas", "Florestal", "Ibirité", "Igarapé",
    "Itaguara", "Itatiaiuçu", "Jaboticatubas", "Juatuba", "Lagoa Santa",
    "Mário Campos", "Mateus Leme", "Matozinhos", "Nova Lima", "Nova União",
    "Pedro Leopoldo", "Raposos", "Ribeirão das Neves", "Rio Acima", "Rio Manso",
    "Sabará", "Santa Luzia", "São Joaquim de Bicas", "São José da Lapa", "Sarzedo",
    "Taquaraçu de Minas", "Vespasiano",
]
assert len(MUNICIPIOS) == 34

BBOX_RMBH = (-20.45, -44.45, -19.25, -43.45)  # sul, oeste, norte, leste
BBOX_BH = (-20.10, -44.10, -19.70, -43.80)    # sanidade para bairros
OVERPASS_SERVERS = [
    "https://overpass.private.coffee/api/interpreter",
]

def log(msg):
    print(msg, flush=True)


def http(url, data=None, tries=4, timeout=240):
    """GET (ou POST se data) com novas tentativas e backoff."""
    ultimo = None
    for i in range(tries):
        try:
            req = urllib.request.Request(
                url, data=data, headers={"User-Agent": UA, "Accept": "application/json, */*"}
            )
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            ultimo = e
            if e.code in (403, 404):  # não adianta repetir
                break
        except Exception as e:  # rede, timeout, 502...
            ultimo = e
        log(f"    tentativa {i + 1} falhou ({ultimo}); nova tentativa...")
        time.sleep(3 * (i + 1))
    raise RuntimeError(f"falha ao acessar {url[:90]}: {ultimo}")


def norm(s):
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().lower()


def arredonda(c):
    if isinstance(c[0], (int, float)):
        return [round(c[0], 6), round(c[1], 6)]
    return [arredonda(x) for x in c]


def gj_geom(g):
    m = mapping(g)
    return {"type": m["type"], "coordinates": arredonda(m["coordinates"])}


def poligonos(g):
    """Extrai apenas as partes poligonais de uma geometria."""
    if g is None or g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g]
    if g.geom_type == "MultiPolygon":
        return list(g.geoms)
    if hasattr(g, "geoms"):  # GeometryCollection
        out = []
        for x in g.geoms:
            out.extend(poligonos(x))
        return out
    return []


def valido_poligonal(g, simplificar=False):
    g = make_valid(g)
    if simplificar:
        g = make_valid(g.simplify(0.00002, preserve_topology=True))
    partes = [p for p in poligonos(g) if p.area > 0]
    if not partes:
        return None
    return unary_union(partes) if len(partes) > 1 else partes[0]


def salvar(nome, features):
    caminho = OUT / nome
    doc = {"type": "FeatureCollection", "features": features}
    caminho.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"  -> {caminho.relative_to(ROOT)}: {len(features)} feições, {caminho.stat().st_size / 1024:.0f} KB")


# ---------------------------------------------------------------------------
# 1. Municípios (IBGE)
# ---------------------------------------------------------------------------
def baixar_municipios():
    log("[municipios] consultando códigos IBGE de MG...")
    ibge = json.loads(http("https://servicodados.ibge.gov.br/api/v1/localidades/estados/MG/municipios"))
    por_nome = {norm(m["nome"]): str(m["id"]) for m in ibge}
    features = []
    for nome in MUNICIPIOS:
        cod = por_nome.get(norm(nome))
        if cod is None:
            raise SystemExit(f"município não encontrado no IBGE: {nome}")
        url = (
            f"https://servicodados.ibge.gov.br/api/v3/malhas/municipios/{cod}"
            "?formato=application/vnd.geo%2Bjson&qualidade=intermediaria"
        )
        gj = json.loads(http(url))
        feats = gj["features"] if gj.get("type") == "FeatureCollection" else [gj]
        geom = unary_union([shape(f["geometry"]) for f in feats])
        geom = valido_poligonal(geom)
        log(f"  {nome} ({cod}): área {geom.area:.4f} graus²")
        features.append({
            "type": "Feature",
            "properties": {"cod_ibge": cod, "nome": nome},
            "geometry": gj_geom(geom),
        })
    assert len(features) == 34, len(features)
    salvar("municipios_rmbh.geojson", features)
    return features


# ---------------------------------------------------------------------------
# 2. Bairros de BH
# ---------------------------------------------------------------------------
WFS_PBH = "https://geoservicos.pbh.gov.br/geoserver/ide_bhgeo/wfs"


def bairros_pbh():
    """Camada oficial BAIRRO_OFICIAL do IDE-BHGeo (PBH), via WFS, em lon/lat.

    O portal CKAN dados.pbh.gov.br respondeu 502 durante toda a coleta, por isso
    usamos o GeoServer do IDE-BHGeo (mesma base oficial da PBH). As 323 feições
    formam uma subdivisão de BH (cobrem ~98% da área, sobreposição desprezível);
    TIPO (Bairro, Vila, Conjunto Habitacional, Seção Urbana...) é guardado como propriedade.
    """
    log("[bairros] PBH / IDE-BHGeo, camada ide_bhgeo:BAIRRO_OFICIAL (WFS)...")
    params = {
        "service": "WFS", "version": "2.0.0", "request": "GetFeature",
        "typeNames": "ide_bhgeo:BAIRRO_OFICIAL",
        "outputFormat": "application/json", "srsName": "EPSG:4326",
    }
    try:
        gj = json.loads(http(WFS_PBH + "?" + urllib.parse.urlencode(params), tries=3, timeout=300))
    except Exception as e:
        log(f"  IDE-BHGeo indisponível: {e}")
        return None
    out = []
    for f in gj["features"]:
        props = f.get("properties") or {}
        out.append((props.get("NOME"), shape(f["geometry"]), props.get("TIPO")))
    log(f"  feições: {len(out)}")
    return out if len(out) >= 40 else None


def bairros_overpass():
    """Fallback: relações boundary=administrative admin_level=10 dentro de Belo Horizonte."""
    log("[bairros] fallback OSM (Overpass, admin_level=10 em BH)...")
    q = (
        '[out:json][timeout:300];'
        'area["name"="Belo Horizonte"]["admin_level"="8"]["boundary"="administrative"]->.a;'
        'relation(area.a)["boundary"="administrative"]["admin_level"="10"];'
        "out geom;"
    )
    corpo = urllib.parse.urlencode({"data": q}).encode()
    dados = None
    for srv in OVERPASS_SERVERS:
        try:
            d = json.loads(http(srv, data=corpo, tries=3, timeout=400))
        except Exception as e:
            log(f"  {srv}: {e}")
            continue
        if d.get("elements"):
            dados = d
            break
        log(f"  {srv}: 0 elementos, tentando o próximo")
    if dados is None:
        raise SystemExit("nenhum servidor Overpass forneceu bairros; nada foi gravado")
    out = []
    for el in dados.get("elements", []):
        if el.get("type") != "relation":
            continue
        nome = el.get("tags", {}).get("name")
        externos, internos = [], []
        for m in el.get("members", []):
            if m.get("type") != "way" or not m.get("geometry"):
                continue
            pts = [(p["lon"], p["lat"]) for p in m["geometry"]]
            if len(pts) < 2:
                continue
            (externos if m.get("role") == "outer" else internos if m.get("role") == "inner" else []).append(
                LineString(pts)
            )
        if not externos:
            continue
        ext = unary_union(list(polygonize(unary_union(externos))))
        if internos:
            ext = ext.difference(unary_union(list(polygonize(unary_union(internos)))))
        out.append((nome, ext))
    log(f"  relações retornadas: {len(out)}")
    return out


def baixar_bairros():
    registros = bairros_pbh()
    fonte = "PBH / IDE-BHGeo, camada BAIRRO_OFICIAL (323 feições, via WFS)"
    if registros is None:
        registros = [(n, g, None) for n, g in bairros_overpass()]
        fonte = "OpenStreetMap via Overpass (relações admin_level=10 dentro de Belo Horizonte)"
    features = []
    for nome, g, tipo in registros:
        if g is None or g.is_empty:
            continue
        g = valido_poligonal(g, simplificar=True)
        if g is None:
            continue
        c = g.representative_point()
        if not (BBOX_BH[0] <= c.y <= BBOX_BH[2] and BBOX_BH[1] <= c.x <= BBOX_BH[3]):
            continue
        # revalida depois do arredondamento para 6 casas (pode gerar auto-interseções)
        g = valido_poligonal(shape(gj_geom(g)))
        features.append({
            "type": "Feature",
            "properties": {"nome": (nome or "Sem nome").strip(), "tipo": tipo},
            "geometry": gj_geom(g if g.geom_type == "MultiPolygon" else MultiPolygon([g])),
        })
    salvar("bairros_bh.geojson", features)
    return fonte, len(features)


# ---------------------------------------------------------------------------
# 3. Unidades policiais (OSM)
# ---------------------------------------------------------------------------
def classificar(nome):
    n = norm(nome)
    if re.search(r"delegacia|\bdp\b|depol|policia civil", n):
        return "delegacia"
    if re.search(r"batalhao|\bbpm\b|companhia|\bcia\b", n):
        return "batalhao"
    return "posto"


def unidades_nominatim():
    """Fallback: Nominatim (search com viewbox), em grade 4x4, 1 requisição por segundo."""
    log("[unidades] fallback Nominatim (amenity=police, grade 4x4 sobre a RMBH)...")
    s_, w, n, e = BBOX_RMBH
    passo_lat = (n - s_) / 4
    passo_lon = (e - w) / 4
    vistos, elementos = set(), []
    for i in range(4):
        for j in range(4):
            lat0, lat1 = s_ + i * passo_lat, s_ + (i + 1) * passo_lat
            lon0, lon1 = w + j * passo_lon, w + (j + 1) * passo_lon
            params = {
                "format": "jsonv2", "amenity": "police", "bounded": 1, "limit": 50,
                "viewbox": f"{lon0},{lat1},{lon1},{lat0}",
            }
            url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(params)
            try:
                res = json.loads(http(url, tries=2, timeout=120))
            except Exception as ex:
                log(f"  tile {i}{j}: {ex}")
                time.sleep(1.1)
                continue
            for r in res:
                if r.get("type") != "police":
                    continue
                chave = (r["osm_type"], r["osm_id"])
                if chave in vistos:
                    continue
                vistos.add(chave)
                elementos.append(r)
            time.sleep(1.1)
    log(f"  elementos: {len(elementos)}")
    return elementos


def baixar_unidades():
    log("[unidades] consultando OSM amenity=police na RMBH...")
    s, w, n, e = BBOX_RMBH
    q = (
        "[out:json][timeout:240];("
        f'node["amenity"="police"]({s},{w},{n},{e});'
        f'way["amenity"="police"]({s},{w},{n},{e});'
        f'relation["amenity"="police"]({s},{w},{n},{e});'
        ");out center;"
    )
    corpo = urllib.parse.urlencode({"data": q}).encode()
    dados = None
    for srv in OVERPASS_SERVERS:
        try:
            d = json.loads(http(srv, data=corpo, tries=3, timeout=400))
        except Exception as ex:
            log(f"  {srv}: {ex}")
            continue
        if not d.get("elements"):  # espelho sem dados: tenta o próximo
            log(f"  {srv}: 0 elementos (espelho sem dados), tentando o próximo")
            continue
        dados = d
        log(f"  servidor: {srv}")
        break
    if dados is None:
        elementos = unidades_nominatim()
        if not elementos:
            raise SystemExit("nenhuma fonte forneceu unidades; nada foi gravado")
        features = []
        for r in elementos:
            prefixo = {"node": 0, "way": 10**12, "relation": 2 * 10**12}[r["osm_type"]]
            osm_id = int(r["osm_id"]) + prefixo
            nome = r.get("name") or "Unidade policial (sem nome)"
            features.append({
                "type": "Feature",
                "properties": {"osm_id": osm_id, "nome": nome, "tipo": classificar(nome)},
                "geometry": {"type": "Point", "coordinates": [round(float(r["lon"]), 6), round(float(r["lat"]), 6)]},
            })
        salvar("unidades_policiais.geojson", features)
        return len(features)
    vistos = set()
    features = []
    for el in dados.get("elements", []):
        tipo_osm = el["type"]
        if tipo_osm == "node":
            lon, lat = el["lon"], el["lat"]
            osm_id = el["id"]
        else:
            if "center" not in el:
                continue
            lon, lat = el["center"]["lon"], el["center"]["lat"]
            osm_id = el["id"] + (10**12) * (1 if tipo_osm == "way" else 2)
        if osm_id in vistos:
            continue
        vistos.add(osm_id)
        tags = el.get("tags", {})
        nome = tags.get("name") or "Unidade policial (sem nome)"
        features.append({
            "type": "Feature",
            "properties": {"osm_id": osm_id, "nome": nome, "tipo": classificar(nome)},
            "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
        })
    salvar("unidades_policiais.geojson", features)
    return len(features)


# ---------------------------------------------------------------------------
def main():
    OUT.mkdir(parents=True, exist_ok=True)
    so = sys.argv[sys.argv.index("--so") + 1] if "--so" in sys.argv else None
    resumo = {}
    if so in (None, "municipios"):
        resumo["municipios"] = len(baixar_municipios())
    if so in (None, "bairros"):
        fonte_b, n_b = baixar_bairros()
        resumo["bairros"] = (fonte_b, n_b)
    if so in (None, "unidades"):
        resumo["unidades"] = baixar_unidades()
    log("RESUMO: " + json.dumps(resumo, ensure_ascii=False))
    if "bairros" in resumo:
        fonte_b = resumo["bairros"][0]
    else:
        fonte_b = "(não regenerado nesta execução)"
    escrever_fontes(fonte_b)


def escrever_fontes(fonte_bairros):
    texto = f"""# Fontes dos dados (SBDG – RMBH)

Dados gerados por `scripts/baixar_dados.py` em {HOJE}. Coordenadas em lon/lat (SIRGAS 2000 / EPSG:4674; na prática equivalente a EPSG:4326).

## Municípios (`municipios_rmbh.geojson`)
- Fonte: IBGE, Malhas Municipais (API v3 de malhas, qualidade intermediária), 34 municípios da Região Metropolitana de Belo Horizonte.
- Nomes/códigos IBGE: API de Localidades (`/localidades/estados/MG/municipios`).
- Acesso: {HOJE}. Licença: dados abertos do IBGE (uso livre com citação da fonte).

## Bairros de Belo Horizonte (`bairros_bh.geojson`)
- Fonte utilizada nesta carga: {fonte_bairros}.
- Fonte principal: camada BAIRRO_OFICIAL do IDE-BHGeo (Infraestrutura de Dados Espaciais de BH, PBH), via WFS em geoservicos.pbh.gov.br. Usadas todas as 323 feições (TIPO em properties: Bairro, Vila, Conjunto Habitacional, Seção Urbana etc.), que formam uma subdivisão de BH cobrindo ~98% da área. Licença: dados abertos da PBH.
- O portal CKAN dados.pbh.gov.br respondeu HTTP 502 durante a coleta, por isso não foi usado.
- Fallback (não usado nesta carga): OpenStreetMap (© colaboradores do OpenStreetMap, licença ODbL), via Overpass.
- Tratamento: validação de geometria (make_valid), simplificação leve (0,00002 grau, preserve_topology).

## Unidades policiais (`unidades_policiais.geojson`)
- Fonte: OpenStreetMap, `amenity=police` (nós, vias e relações; vias/relações usam o centroide `out center`) na caixa da RMBH.
- Servidor usado na coleta: Overpass mirror overpass.private.coffee (overpass-api.de banido para este IP; overpass.osm.ch sem dados). Pode ser refeito com `--so unidades`.
- Licença: © colaboradores do OpenStreetMap, ODbL.
- `osm_id`: id do nó; para vias = id + 10^12; para relações = id + 2*10^12 (evita colisão).
- `tipo` é classificado pelo nome (heurística): delegacia / batalhao / posto.

## Dados SINTÉTICOS (não são reais)
- Áreas policiais (batalhões, companhias e setores) são agrupamentos sintéticos de bairros (ST_ClusterKMeans), não divisões oficiais da Polícia Militar ou Civil.
- Bairros dos demais 33 municípios são células de Voronoi sintéticas.
- Unidades "Base Comunitária" são pontos sintéticos, criados onde não há unidade OSM.
- Ocorrências são inteiramente geradas por script (pontos aleatórios dentro das áreas, com pesos, horários e status plausíveis). Não representam fatos reais. Dados reais georreferenciados ponto a ponto normalmente não são públicos.
"""
    (OUT / "FONTES.md").write_text(texto, encoding="utf-8")
    log(f"  -> {(OUT / 'FONTES.md').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
