"""Triggers, constraints e views de db/init, exercitados direto em SQL (cada teste faz rollback)."""
import psycopg
import pytest
from psycopg import errors

from conftest import P_FORA, P_M2, P_SET1, P_SET2, P_SET3, ponto


def inserir_ocorrencia(conn, p, **extra):
    cols = {"tipo_id": 1, "data_hora": "2026-05-01T10:00:00-03:00", **extra}
    nomes = ", ".join([*cols, "geom"])
    valores = ", ".join(["%s"] * len(cols)) + f", {ponto(*p)}"
    return conn.execute(f"INSERT INTO ocorrencia ({nomes}) VALUES ({valores}) RETURNING id, unidade_id",
                        list(cols.values())).fetchone()


def unidade_nome(conn, uid):
    return conn.execute("SELECT nome FROM unidade_policial WHERE id = %s", [uid]).fetchone()["nome"]


def env(x1, y1, x2, y2):
    return f"ST_Multi(ST_MakeEnvelope({x1}, {y1}, {x2}, {y2}, 4674))"


# ---------------------------------------------------------------- R1 + R5: ocorrência
def test_ocorrencia_fora_da_rmbh_e_rejeitada(conn):
    with pytest.raises(errors.CheckViolation, match="fora da área de atuação"):
        inserir_ocorrencia(conn, P_FORA)


@pytest.mark.parametrize("ponto_,esperada", [(P_SET1, "U1"), (P_SET3, "U2"), (P_SET2, "U1"), (P_M2, "U3")])
def test_unidade_atribuida_no_insert(conn, ponto_, esperada):
    # setor com unidade -> a dele; setor sem unidade ou fora de área policial -> mais próxima (KNN)
    _, uid = inserir_ocorrencia(conn, ponto_).values()
    assert unidade_nome(conn, uid) == esperada


def test_unidade_reatribuida_quando_geom_muda(conn):
    oid, uid = inserir_ocorrencia(conn, P_SET1).values()
    assert unidade_nome(conn, uid) == "U1"
    conn.execute(f"UPDATE ocorrencia SET geom = {ponto(*P_SET3)} WHERE id = %s", [oid])
    novo = conn.execute("SELECT unidade_id FROM ocorrencia WHERE id = %s", [oid]).fetchone()["unidade_id"]
    assert unidade_nome(conn, novo) == "U2"


def test_unidade_explicita_e_mantida_ao_mover(conn, ids):
    oid, _ = inserir_ocorrencia(conn, P_SET1).values()
    conn.execute(f"UPDATE ocorrencia SET geom = {ponto(*P_SET3)}, unidade_id = %s WHERE id = %s", [ids["U3"], oid])
    assert conn.execute("SELECT unidade_id FROM ocorrencia WHERE id = %s", [oid]).fetchone()["unidade_id"] == ids["U3"]


def test_mover_para_fora_da_rmbh_e_rejeitado(conn):
    oid, _ = inserir_ocorrencia(conn, P_SET1).values()
    with pytest.raises(errors.CheckViolation):
        conn.execute(f"UPDATE ocorrencia SET geom = {ponto(*P_FORA)} WHERE id = %s", [oid])


def test_status_invalido_e_rejeitado(conn):
    with pytest.raises(errors.CheckViolation):
        inserir_ocorrencia(conn, P_SET1, status="inexistente")


# ---------------------------------------------------------------- R2 + R3: bairro
def inserir_bairro(conn, mun, geom_sql, nome="X"):
    return conn.execute(
        f"INSERT INTO bairro (nome, municipio_id, geom) VALUES (%s, %s, {geom_sql})", [nome, mun])


def test_bairro_fora_do_municipio(conn, ids):
    with pytest.raises(errors.CheckViolation, match="não está contido no município"):
        inserir_bairro(conn, ids["M2"], env(-44.0, -20.0, -43.95, -19.9))  # geometria de B1 em M2


def test_bairro_sobreposto(conn, ids):
    with pytest.raises(errors.CheckViolation, match="sobrepõe"):
        inserir_bairro(conn, ids["M1"], env(-43.98, -20.0, -43.93, -19.9))  # invade B1 e B2


def test_bairro_vizinho_que_apenas_toca_e_aceito(conn, ids):
    # M2 está vazio de bairros além de B3; um bairro em M1 colado à borda de B1/B2 não cabe, então
    # remove B3 e recria dividido em dois bairros que apenas se tocam.
    conn.execute("DELETE FROM bairro WHERE nome = 'B3'")
    inserir_bairro(conn, ids["M2"], env(-43.90, -20.0, -43.85, -19.9), "B3a")
    inserir_bairro(conn, ids["M2"], env(-43.85, -20.0, -43.80, -19.9), "B3b")


def test_bairro_geometria_invalida(conn, ids):
    gravata = ("ST_Multi(ST_GeomFromText('POLYGON((-43.99 -19.99, -43.96 -19.91, -43.96 -19.99, -43.99 -19.91, "
               "-43.99 -19.99))', 4674))")
    with pytest.raises(errors.CheckViolation, match="Geometria inválida"):
        inserir_bairro(conn, ids["M1"], gravata)


def test_bairro_com_tipo_de_geometria_errado(conn, ids):
    with pytest.raises(psycopg.Error):  # geometry(MultiPolygon): ponto não entra
        inserir_bairro(conn, ids["M1"], ponto(-43.98, -19.95))


# ---------------------------------------------------------------- R4: área policial
def inserir_area(conn, nome, nivel, pai, geom_sql):
    pai_id = None if pai is None else conn.execute("SELECT id FROM area_policial WHERE nome = %s", [pai]).fetchone()["id"]
    return conn.execute(
        f"INSERT INTO area_policial (nome, nivel, pai_id, geom) VALUES (%s, %s, %s, {geom_sql})", [nome, nivel, pai_id])


def test_area_valida_e_aceita(conn):
    inserir_area(conn, "SETX", "setor", "CIA2", env(-43.94, -19.99, -43.92, -19.91))


def test_batalhao_nao_pode_ter_pai(conn):
    with pytest.raises(errors.CheckViolation, match="Batalhão não pode ter área pai"):
        inserir_area(conn, "BATX", "batalhao", "BAT1", env(-44.0, -20.0, -43.9, -19.9))


def test_companhia_exige_pai(conn):
    with pytest.raises(errors.CheckViolation, match="exige área pai"):
        inserir_area(conn, "CIAX", "companhia", None, env(-44.0, -20.0, -43.95, -19.9))


def test_setor_nao_pode_ser_filho_de_batalhao(conn):
    with pytest.raises(errors.CheckViolation, match="Hierarquia inválida"):
        inserir_area(conn, "SETX", "setor", "BAT1", env(-44.0, -20.0, -43.99, -19.9))


def test_setor_fora_da_companhia(conn):
    with pytest.raises(errors.CheckViolation, match="não está contida"):
        inserir_area(conn, "SETX", "setor", "CIA1", env(-43.94, -20.0, -43.92, -19.9))  # dentro da CIA2


def test_companhia_fora_do_batalhao(conn):
    with pytest.raises(errors.CheckViolation, match="não está contida"):
        inserir_area(conn, "CIAX", "companhia", "BAT1", env(-43.90, -20.0, -43.80, -19.9))  # em M2


def test_nivel_invalido(conn):
    with pytest.raises(errors.CheckViolation):
        inserir_area(conn, "Z", "regiao", None, env(-44.0, -20.0, -43.9, -19.9))


# ---------------------------------------------------------------- R6 + R7: unidade
def inserir_unidade(conn, p, **extra):
    return conn.execute(
        f"INSERT INTO unidade_policial (nome, tipo, geom) VALUES ('UX', 'posto', {ponto(*p)}) RETURNING area_id").fetchone()


def test_unidade_recebe_setor_que_a_contem(conn, ids):
    assert inserir_unidade(conn, (-43.98, -19.99))["area_id"] == ids["SET1"]


def test_unidade_em_municipio_sem_area_fica_sem_area(conn):
    assert inserir_unidade(conn, P_M2)["area_id"] is None


def test_unidade_fora_da_rmbh_e_rejeitada(conn):
    with pytest.raises(errors.CheckViolation, match="Unidade policial fora"):
        inserir_unidade(conn, P_FORA)


def test_mover_unidade_para_fora_da_rmbh_e_rejeitado(conn, ids):
    with pytest.raises(errors.CheckViolation):
        conn.execute(f"UPDATE unidade_policial SET geom = {ponto(*P_FORA)} WHERE id = %s", [ids["U1"]])


def test_tipo_de_unidade_invalido(conn):
    with pytest.raises(errors.CheckViolation):
        conn.execute(f"INSERT INTO unidade_policial (nome, tipo, geom) VALUES ('Y', 'quartel', {ponto(*P_SET1)})")


# ---------------------------------------------------------------- views e índices
def test_views_batem_com_as_tabelas_base(conn):
    for p in (P_SET1, P_SET1, P_SET3, P_M2):
        inserir_ocorrencia(conn, p)
    base = conn.execute("SELECT count(*) AS n FROM ocorrencia").fetchone()["n"]
    assert conn.execute("SELECT count(*) AS n FROM vw_ocorrencia_detalhe").fetchone()["n"] == base
    assert conn.execute("SELECT sum(total) AS n FROM vw_bairro_estatistica").fetchone()["n"] == base
    assert conn.execute("SELECT count(*) AS n FROM vw_bairro_estatistica").fetchone()["n"] == \
        conn.execute("SELECT count(*) AS n FROM bairro").fetchone()["n"]


def test_view_detalhe_deriva_bairro_municipio_e_setor(conn):
    oid, _ = inserir_ocorrencia(conn, P_SET3).values()
    v = conn.execute("SELECT bairro, municipio, setor, unidade FROM vw_ocorrencia_detalhe WHERE id = %s", [oid]).fetchone()
    assert v == {"bairro": "B2", "municipio": "M1", "setor": "SET3", "unidade": "U2"}


def test_indices_espaciais_existem(conn):
    nomes = {r["indexname"] for r in conn.execute("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")}
    assert {"ocorrencia_geom_idx", "unidade_policial_geom_idx", "bairro_geom_idx",
            "unidade_policial_geog_idx"} <= nomes


def test_knn_usa_indice_gist(conn):
    conn.execute("SET LOCAL enable_seqscan = off")  # tabela minúscula: força a escolha do planejador
    plano = "\n".join(r["QUERY PLAN"] for r in conn.execute(
        f"EXPLAIN SELECT id FROM unidade_policial ORDER BY geom <-> {ponto(*P_SET1)} LIMIT 1"))
    assert "unidade_policial_geom_idx" in plano and "Order By" in plano
