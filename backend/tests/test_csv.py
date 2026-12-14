"""POST /api/ocorrencias/importar."""
import time

import pytest

from conftest import P_FORA

H = "lat,lon,tipo,data_hora,descricao,status\n"
L = "-19.92,-43.98,Furto,2026-05-01T10:00:00,teste,aberta\n"


def importar(client, conteudo, nome="a.csv"):
    dados = conteudo if isinstance(conteudo, bytes) else conteudo.encode("utf-8")
    return client.post("/api/ocorrencias/importar", files={"arquivo": (nome, dados, "text/csv")})


def total(client):
    return len(client.get("/api/ocorrencias").json()["features"])


def test_importacao_valida_por_nome_e_por_id(client, limpo):
    r = importar(client, H + L + "-19.91,-43.93,3,2026-05-01T10:00:00-03:00,,\n")
    assert r.status_code == 200 and r.json() == {"inseridas": 2, "rejeitadas": []}
    assert total(client) == 28


def test_cabecalho_em_outra_ordem_e_caixa(client, limpo):
    assert importar(client, "TIPO,Data_Hora,LON,LAT\nFurto,2026-05-01T10:00:00,-43.94,-19.92\n").json()["inseridas"] == 1


def test_bom_utf8(client, limpo):
    assert importar(client, "﻿" + H + L).json()["inseridas"] == 1


def test_separador_ponto_e_virgula_com_virgula_decimal(client, limpo):
    r = importar(client, "lat;lon;tipo;data_hora;descricao\n-19,92;-43,94;Furto;2026-05-01T10:00:00;com acento: ação\n")
    assert r.json() == {"inseridas": 1, "rejeitadas": []}
    f = client.get("/api/ocorrencias?tipo=3").json()["features"]
    assert any(x["properties"]["descricao"] == "com acento: ação" for x in f)


def test_ponto_e_virgula_com_ponto_decimal_tambem_funciona(client, limpo):
    assert importar(client, "lat;lon;tipo;data_hora\n-19.92;-43.94;Furto;2026-05-01T10:00:00\n").json()["inseridas"] == 1


def test_linhas_em_branco_sao_ignoradas(client, limpo):
    r = importar(client, H + "\n" + L + "\n\n")
    assert r.json() == {"inseridas": 1, "rejeitadas": []}


def test_virgula_entre_aspas(client, limpo):
    assert importar(client, H + '-19.92,-43.98,Furto,2026-05-01T10:00:00,"com arma, no ponto",aberta\n').json()["inseridas"] == 1
    d = client.get("/api/ocorrencias?tipo=3").json()["features"]
    assert any(f["properties"]["descricao"] == "com arma, no ponto" for f in d)


def test_data_sem_fuso_so_data_e_vazia(client, limpo):
    r = importar(client, H + "-19.92,-43.98,Furto,2026-05-01 10:00:00,,\n-19.92,-43.98,Furto,2026-05-01,,\n-19.92,-43.98,Furto,,,\n")
    assert r.json()["inseridas"] == 3


def test_linhas_rejeitadas_nao_abortam_as_demais(client, limpo):
    r = importar(client, H + "abc,-43.94,Furto,2026-05-01T10:00:00,,\n"
                         f"{P_FORA[1]},{P_FORA[0]},Furto,2026-05-01T10:00:00,,\n"
                         "-19.92,-43.94,Zzz,2026-05-01T10:00:00,,\n"
                         "-19.92,-43.94,Furto,2026-05-01T10:00:00,,xx\n"
                         "-19.92,-43.94,Furto,ontem,,\n"
                         "nan,-43.94,Furto,2026-05-01T10:00:00,,\n"
                         "95,-43.94,Furto,2026-05-01T10:00:00,,\n" + L).json()
    assert r["inseridas"] == 1
    assert [x["linha"] for x in r["rejeitadas"]] == [2, 3, 4, 5, 6, 7, 8]
    assert "fora da área de atuação" in r["rejeitadas"][1]["motivo"]
    assert "tipo desconhecido" in r["rejeitadas"][2]["motivo"]


def test_linha_com_numero_de_colunas_errado(client, limpo):
    r = importar(client, H + "-19.92,-43.94\n" + "-19.92,-43.94,Furto,2026-05-01T10:00:00,,aberta,extra\n").json()
    assert r["inseridas"] == 0
    assert "menos colunas" in r["rejeitadas"][0]["motivo"] and "mais colunas" in r["rejeitadas"][1]["motivo"]


@pytest.mark.parametrize("conteudo,trecho", [
    ("", "vazio"), ("a,b\n1,2\n", "colunas obrigatórias"), (b"\xff\xfe\x00bin", "UTF-8"),
    ("lat,lon,tipo,data_hora\n".encode("utf-16"), "UTF-8"),
    ("ação\n".encode("latin-1") * 3, "UTF-8"),
])
def test_arquivo_invalido_422(client, limpo, conteudo, trecho):
    r = importar(client, conteudo)
    assert r.status_code == 422 and trecho in r.json()["detail"]


def test_so_cabecalho_nao_insere_nada(client, limpo):
    assert importar(client, H).json() == {"inseridas": 0, "rejeitadas": []}


def test_sem_arquivo_422(client, limpo):
    assert client.post("/api/ocorrencias/importar").status_code == 422


def test_arquivo_grande(client, limpo):
    linhas = "".join(f"{-19.99 + (i % 90) / 1000:.5f},{-43.99 + (i % 90) / 1000:.5f},{1 + i % 10},"
                     f"2026-06-01T{i % 24:02d}:00:00-03:00,linha {i},aberta\n" for i in range(3000))
    t = time.time()
    r = importar(client, H + linhas)
    assert r.json() == {"inseridas": 3000, "rejeitadas": []}
    assert time.time() - t < 60
