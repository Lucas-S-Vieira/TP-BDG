"""Rotas de docs/API.md contra o mini-mundo."""
import threading

import pytest

from conftest import P_FORA, P_M2, P_SET1, P_SET3

QUADRO_M1 = {"type": "Polygon", "coordinates": [[[-44.0, -20.0], [-43.9, -20.0], [-43.9, -19.9], [-44.0, -19.9], [-44.0, -20.0]]]}


def novo(client, **extra):
    corpo = {"tipo_id": 1, "lon": P_SET1[0], "lat": P_SET1[1], **extra}
    return client.post("/api/ocorrencias", json=corpo)


# ------------------------------------------------------------------ apoio e camadas
def test_health(client, dados):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok", "ocorrencias": 26}


def test_tipos_e_municipios(client, dados):
    assert len(client.get("/api/tipos").json()) == 10
    assert [m["nome"] for m in client.get("/api/municipios").json()] == ["M1", "M2"]


@pytest.mark.parametrize("url,n", [("/api/camadas/municipios", 2), ("/api/camadas/bairros", 3),
                                   ("/api/camadas/bairros?municipio_id=1", None), ("/api/camadas/areas", 6),
                                   ("/api/camadas/areas?nivel=setor", 3), ("/api/camadas/unidades", 3)])
def test_camadas(client, dados, url, n):
    r = client.get(url)
    assert r.status_code == 200 and r.json()["type"] == "FeatureCollection"
    if n is not None:
        assert len(r.json()["features"]) == n


# ------------------------------------------------------------------ listagem e filtros
def listar(client, **params):
    r = client.get("/api/ocorrencias", params=params)
    assert r.status_code == 200, r.text
    return r.json()["features"]


def test_listar_sem_filtros(client, dados):
    fs = listar(client)
    assert len(fs) == 26
    assert {"id", "tipo", "cor", "data_hora", "status", "unidade", "bairro", "municipio", "setor"} <= set(fs[0]["properties"])


def test_filtros_tipo_status_municipio(client, dados):
    assert len(listar(client, tipo=6)) == 22
    assert len(listar(client, tipo=[1, 3])) == 2
    assert len(listar(client, status="encerrada")) == 1
    assert len(listar(client, status=["encerrada", "em_atendimento"])) == 2
    assert len(listar(client, municipio_id=2)) == 1  # M2: só a D (id do M2 = 2)


def test_filtro_periodo_data_so_inclui_o_dia_inteiro(client, dados):
    assert len(listar(client, de="2026-05-03", ate="2026-05-03")) == 2          # C e D
    assert len(listar(client, ate="2026-05-02T12:00:00-03:00")) == 1             # só A


def test_filtro_faixa_horaria_e_virada_de_meia_noite(client, dados):
    assert len(listar(client, hora_de=10, hora_ate=10)) == 1                       # A
    assert len(listar(client, hora_de=22, hora_ate=3)) == 2                        # B (23h) e C (2h)


def test_filtro_bbox_e_limite(client, dados):
    assert len(listar(client, bbox="-44,-20,-43.97,-19.9")) == 3                   # A, B, F
    assert len(listar(client, limite=5)) == 5


@pytest.mark.parametrize("params", [{"bbox": "1,2,3"}, {"bbox": "a,b,c,d"}, {"bbox": "nan,0,1,1"},
                                    {"bbox": "5,0,1,1"}, {"status": "x"}, {"de": "ontem"}, {"hora_de": 24},
                                    {"limite": 0}, {"tipo": "abc"}])
def test_filtros_invalidos_422_em_portugues(client, dados, params):
    r = client.get("/api/ocorrencias", params=params)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


# ------------------------------------------------------------------ CRUD
def test_detalhe_404_e_id_invalido(client, dados):
    assert client.get("/api/ocorrencias/99999999").status_code == 404
    r = client.get("/api/ocorrencias/abc")
    assert r.status_code == 422 and r.json()["detail"] == "id: deve ser um número inteiro"


def test_criar_minimo_atribui_unidade_e_defaults(client, limpo):
    r = novo(client)
    assert r.status_code == 201
    p = r.json()["properties"]
    assert p["status"] == "aberta" and p["unidade"] == "U1" and p["bairro"] == "B1" and p["setor"] == "SET1"
    assert client.get(f"/api/ocorrencias/{p['id']}").json()["properties"]["id"] == p["id"]


def test_criar_com_data_hora_e_status_explicitos(client, limpo):
    r = novo(client, data_hora="2026-05-01T14:30:00-03:00", status="em_atendimento", descricao="teste")
    p = r.json()["properties"]
    assert r.status_code == 201 and p["status"] == "em_atendimento" and p["descricao"] == "teste"
    assert p["data_hora"].startswith("2026-05-01T14:30:00") and p["data_hora"].endswith("-03:00")


def test_criar_data_hora_com_outro_fuso_e_convertida(client, limpo):
    p = novo(client, data_hora="2026-05-01T14:30:00+09:00").json()["properties"]
    assert p["data_hora"].startswith("2026-05-01T02:30:00") and p["data_hora"].endswith("-03:00")


def test_criar_data_hora_sem_fuso_usa_sao_paulo(client, limpo):
    p = novo(client, data_hora="2026-05-01T14:30:00").json()["properties"]
    assert p["data_hora"].startswith("2026-05-01T14:30:00") and p["data_hora"].endswith("-03:00")


@pytest.mark.parametrize("extra,trecho", [
    ({"status": "x"}, "status"), ({"tipo_id": 999}, "Referência inexistente (tipo_id)"),
    ({"lat": 91}, "lat"), ({"lon": 181}, "lon"), ({"lat": "nan"}, "lat"), ({"data_hora": "ontem"}, "data_hora"),
    ({"lat": P_FORA[1], "lon": P_FORA[0]}, "fora da área de atuação"),
])
def test_criar_invalido(client, limpo, extra, trecho):
    r = novo(client, **extra)
    assert r.status_code == 422 and trecho in r.json()["detail"]


def test_criar_sem_corpo_ou_json_invalido(client, limpo):
    assert client.post("/api/ocorrencias", json={}).status_code == 422
    r = client.post("/api/ocorrencias", content="{x", headers={"content-type": "application/json"})
    assert r.status_code == 422


def test_patch_campos_isolados(client, limpo):
    oid = novo(client).json()["properties"]["id"]
    assert client.patch(f"/api/ocorrencias/{oid}", json={"tipo_id": 3}).json()["properties"]["tipo"] == "Furto"
    assert client.patch(f"/api/ocorrencias/{oid}", json={"descricao": "nova"}).json()["properties"]["descricao"] == "nova"
    assert client.patch(f"/api/ocorrencias/{oid}", json={"descricao": None}).json()["properties"]["descricao"] is None
    assert client.patch(f"/api/ocorrencias/{oid}", json={"status": "encerrada"}).json()["properties"]["status"] == "encerrada"
    assert client.patch(f"/api/ocorrencias/{oid}", json={}).status_code == 200   # sem mudanças


def test_patch_mover_reatribui_unidade(client, limpo):
    oid = novo(client).json()["properties"]["id"]
    p = client.patch(f"/api/ocorrencias/{oid}", json={"lon": P_SET3[0], "lat": P_SET3[1]}).json()["properties"]
    assert p["unidade"] == "U2" and p["setor"] == "SET3"


@pytest.mark.parametrize("corpo,codigo", [({"lat": -19.9}, 422), ({"lon": -43.9}, 422), ({"tipo_id": None}, 422),
                                          ({"status": None}, 422), ({"tipo_id": 999}, 422),
                                          ({"lat": P_FORA[1], "lon": P_FORA[0]}, 422)])
def test_patch_invalido(client, limpo, corpo, codigo):
    oid = novo(client).json()["properties"]["id"]
    assert client.patch(f"/api/ocorrencias/{oid}", json=corpo).status_code == codigo


def test_patch_e_delete_inexistentes(client, limpo):
    assert client.patch("/api/ocorrencias/99999999", json={"status": "encerrada"}).status_code == 404
    assert client.delete("/api/ocorrencias/99999999").status_code == 404


def test_delete_e_leitura_seguinte(client, limpo):
    oid = novo(client).json()["properties"]["id"]
    assert client.delete(f"/api/ocorrencias/{oid}").status_code == 204
    assert client.get(f"/api/ocorrencias/{oid}").status_code == 404
    assert client.delete(f"/api/ocorrencias/{oid}").status_code == 404
    assert len(listar(client)) == 26


def test_concorrencia_posts_e_patches(client, limpo):
    resultados, erros = [], []

    def trabalho(i):
        try:
            lon, lat = (P_SET1 if i % 2 else P_SET3)
            r = client.post("/api/ocorrencias", json={"tipo_id": 1 + i % 10, "lon": lon, "lat": lat})
            oid = r.json()["properties"]["id"]
            m = client.patch(f"/api/ocorrencias/{oid}", json={"lon": P_M2[0], "lat": P_M2[1], "status": "encerrada"})
            resultados.append((r.status_code, m.status_code, oid, m.json()["properties"]["unidade"]))
        except Exception as e:  # pragma: no cover
            erros.append(e)

    fios = [threading.Thread(target=trabalho, args=(i,)) for i in range(30)]
    [f.start() for f in fios]
    [f.join() for f in fios]
    assert not erros
    assert all(c == 201 and m == 200 and u == "U3" for c, m, _, u in resultados)
    assert len({oid for _, _, oid, _ in resultados}) == 30
    assert len(listar(client)) == 56


# ------------------------------------------------------------------ consultas
def test_raio(client, dados):
    r = client.get("/api/consultas/raio", params={"lat": P_SET1[1], "lon": P_SET1[0], "metros": 500})
    ds = [f["properties"]["distancia_m"] for f in r.json()["features"]]
    assert r.status_code == 200 and len(ds) == 2 and ds == sorted(ds) and ds[0] < 1 and 90 < ds[1] < 120
    assert len(client.get("/api/consultas/raio", params={"lat": P_SET1[1], "lon": P_SET1[0], "metros": 500,
                                                         "tipo": 6}).json()["features"]) == 1


@pytest.mark.parametrize("params", [{"lat": 0, "lon": 0, "metros": 0}, {"lat": 0, "lon": 0, "metros": -5},
                                    {"lat": 100, "lon": 0, "metros": 5}, {"lat": "inf", "lon": 0, "metros": 5},
                                    {"lat": 0, "lon": 0}])
def test_raio_invalido(client, dados, params):
    assert client.get("/api/consultas/raio", params=params).status_code == 422


def poligono(client, geometry, **filtros):
    return client.post("/api/consultas/poligono", json={"geometry": geometry, **filtros})


def test_poligono_resumo(client, dados):
    r = poligono(client, QUADRO_M1)
    assert r.status_code == 200
    assert r.json()["resumo"]["total"] == 25 and len(r.json()["features"]) == 25   # tudo menos D (em M2)
    assert 100 < r.json()["resumo"]["area_km2"] < 120
    assert sum(t["total"] for t in r.json()["resumo"]["por_tipo"]) == 25


def test_poligono_com_filtros_no_corpo(client, dados):
    r = poligono(client, QUADRO_M1, tipo=[6], status=["aberta"], de="2026-05-03", ate="2026-05-10",
                 hora_de=1, hora_ate=13, municipio_id=1)
    assert r.status_code == 200 and r.json()["resumo"]["total"] == 21               # C + 20 do hotspot


def test_poligono_multipolygon_e_furo(client, dados):
    multi = {"type": "MultiPolygon", "coordinates": [QUADRO_M1["coordinates"]]}
    assert poligono(client, multi).json()["resumo"]["total"] == 25
    furo = {"type": "Polygon", "coordinates": [QUADRO_M1["coordinates"][0],
                                               [[-43.93, -19.99], [-43.91, -19.99], [-43.91, -19.95], [-43.93, -19.95], [-43.93, -19.99]]]}
    assert poligono(client, furo).json()["resumo"]["total"] == 5                    # o furo tira os 20 do hotspot


def test_poligono_anel_aberto_e_fechado_automaticamente(client, dados):
    aberto = {"type": "Polygon", "coordinates": [QUADRO_M1["coordinates"][0][:-1]]}
    r = poligono(client, aberto)
    assert r.status_code == 200 and r.json()["resumo"]["total"] == 25


def test_poligono_autointerseccao_e_reparada(client, dados):
    gravata = {"type": "Polygon", "coordinates": [[[-44.0, -20.0], [-43.9, -19.9], [-43.9, -20.0], [-44.0, -19.9], [-44.0, -20.0]]]}
    r = poligono(client, gravata)
    assert r.status_code == 200 and r.json()["resumo"]["area_km2"] > 0


def test_poligono_gigante_nao_estoura(client, dados):
    mundo = {"type": "Polygon", "coordinates": [[[-180, -90], [180, -90], [180, 90], [-180, 90], [-180, -90]]]}
    r = poligono(client, mundo)
    assert r.status_code == 200 and r.json()["resumo"]["total"] == 26
    assert 4e8 < r.json()["resumo"]["area_km2"] < 6e8                                  # ~510 milhões de km2


@pytest.mark.parametrize("geometry", [
    {"type": "Point", "coordinates": [-43.9, -19.9]}, {"type": "LineString", "coordinates": [[0, 0], [1, 1]]},
    {}, {"type": "Polygon"}, {"type": "Polygon", "coordinates": "x"}, {"type": "Polygon", "coordinates": []},
    {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [0, 0]]]},                 # 2 pontos distintos
    {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [2, 0], [0, 0]]]},         # colinear, sem área
    {"type": "Polygon", "coordinates": [[[-400, 0], [1, 0], [1, 1], [-400, 0]]]},   # lon fora de faixa
    {"type": "Polygon", "coordinates": [[[0, -95], [1, 0], [1, 1], [0, -95]]]},     # lat fora de faixa
    {"type": "Polygon", "coordinates": [[["a", 0], [1, 0], [1, 1], ["a", 0]]]},
])
def test_poligono_geometria_invalida_422(client, dados, geometry):
    r = poligono(client, geometry)
    assert r.status_code == 422 and "geometry" in r.json()["detail"]


def test_poligono_filtros_invalidos(client, dados):
    assert poligono(client, QUADRO_M1, status=["zzz"]).status_code == 422
    assert poligono(client, QUADRO_M1, hora_de=25).status_code == 422
    assert poligono(client, QUADRO_M1, de="ontem").status_code == 422
    assert client.post("/api/consultas/poligono", json={}).status_code == 422


def test_unidade_proxima_por_ponto_e_por_ocorrencia(client, dados):
    r = client.get("/api/consultas/unidade-proxima", params={"lat": P_M2[1], "lon": P_M2[0]})
    fs = r.json()["features"]
    assert r.status_code == 200 and [f["properties"]["papel"] for f in fs] == ["unidade", "ligacao"]
    assert fs[0]["properties"]["nome"] == "U3" and 3000 < fs[0]["properties"]["distancia_m"] < 3300
    assert fs[1]["geometry"]["type"] == "LineString"
    oid = listar(client, tipo=3)[0]["properties"]["id"]
    assert client.get("/api/consultas/unidade-proxima", params={"ocorrencia_id": oid}).json()["features"][0]["properties"]["nome"] == "U3"


def test_unidade_proxima_erros_e_ponto_fora_da_rmbh(client, dados):
    assert client.get("/api/consultas/unidade-proxima").status_code == 422
    assert client.get("/api/consultas/unidade-proxima", params={"ocorrencia_id": 99999999}).status_code == 404
    r = client.get("/api/consultas/unidade-proxima", params={"lat": P_FORA[1], "lon": P_FORA[0]})
    assert r.status_code == 200 and r.json()["features"][0]["properties"]["distancia_m"] > 400_000


def test_ranking_e_coropletico(client, dados):
    rk = client.get("/api/consultas/ranking-bairros").json()
    assert rk[0]["bairro"] == "B2" and rk[0]["total"] == 21 and sum(x["total"] for x in rk) == 26
    assert len(client.get("/api/consultas/ranking-bairros?limite=1").json()) == 1
    assert client.get("/api/consultas/ranking-bairros?tipo=1").json()[0]["total"] == 1
    cor = client.get("/api/consultas/coropletico").json()["features"]
    assert sum(f["properties"]["total"] for f in cor) == 26 and len(cor) == 3
    assert len(client.get("/api/consultas/coropletico?municipio_id=2").json()["features"]) == 1


def test_cobertura(client, dados):
    f = client.get("/api/consultas/cobertura?metros=2000").json()["features"]
    assert len(f) == 1 and f[0]["geometry"]["type"] == "MultiPolygon" and f[0]["properties"]["area_km2"] > 0
    assert client.get("/api/consultas/cobertura?metros=0").status_code == 422


def test_fora_cobertura(client, dados):
    r = client.get("/api/consultas/fora-cobertura?metros=1000").json()
    assert r["resumo"]["total"] == 25 and len(r["features"]) == 25 and r["resumo"]["pct"] == 96.15   # só a F está a ~100 m da U1
    assert client.get("/api/consultas/fora-cobertura?metros=100000").json()["resumo"] == {"total": 0, "pct": 0.0}
    assert client.get("/api/consultas/fora-cobertura?metros=1000&municipio_id=2").json()["resumo"]["total"] == 1


def test_fora_cobertura_usa_indice_funcional(db_url):
    import psycopg
    with psycopg.connect(db_url) as c:
        c.execute("SET enable_seqscan = off")
        plano = "\n".join(r[0] for r in c.execute(
            "EXPLAIN SELECT 1 FROM ocorrencia o WHERE NOT EXISTS (SELECT 1 FROM unidade_policial u "
            "WHERE ST_DWithin(u.geom::geography, o.geom::geography, 2000))"))
    assert "unidade_policial_geog_idx" in plano


def test_hotspots(client, dados):
    f = client.get("/api/consultas/hotspots").json()["features"]
    assert len(f) == 1 and f[0]["properties"]["total"] == 20 and f[0]["geometry"]["type"] == "Polygon"
    assert f[0]["properties"]["tipo_predominante"] == "Roubo"


def test_hotspots_sem_cluster_devolve_colecao_vazia(client, dados):
    r = client.get("/api/consultas/hotspots", params={"eps": 1, "minpts": 50})
    assert r.status_code == 200 and r.json() == {"type": "FeatureCollection", "features": []}
    assert client.get("/api/consultas/hotspots?eps=0").status_code == 422
    assert client.get("/api/consultas/hotspots?minpts=0").status_code == 422


def test_estatisticas_resumo(client, dados):
    r = client.get("/api/estatisticas/resumo").json()
    assert r["total"] == 26 and len(r["por_hora"]) == 24 and sum(r["por_hora"]) == 26
    assert sum(r["por_status"].values()) == 26 and r["por_status"]["encerrada"] == 1
    assert client.get("/api/estatisticas/resumo?tipo=999").json()["total"] == 0
