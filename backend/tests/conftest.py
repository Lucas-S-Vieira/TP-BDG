"""Fixtures: banco de teste descartável com db/init aplicado + mini-mundo (tests/mundo.sql).

Como obter o PostgreSQL/PostGIS:
  - TEST_DATABASE_URL=postgresql://usuario:senha@host:porta/postgres  (superusuário; as extensões
    precisam poder ser criadas). Cada sessão cria e apaga um banco próprio sbdg_test_<id>.
  - sem a variável: sobe postgis/postgis:16-3.4 via testcontainers (exige Docker).
"""
import os
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

RAIZ = Path(__file__).resolve().parents[2]
INIT = sorted((RAIZ / "db" / "init").glob("*.sql"))
MUNDO = Path(__file__).with_name("mundo.sql")


@pytest.fixture(scope="session")
def admin_url():
    url = os.getenv("TEST_DATABASE_URL")
    if url:
        yield url
        return
    try:
        from testcontainers.postgres import PostgresContainer
    except ImportError:
        pytest.skip("defina TEST_DATABASE_URL ou instale testcontainers (requirements-dev.txt)")
    try:
        pg = PostgresContainer("postgis/postgis:16-3.4", driver=None)  # já fala com o Docker aqui
        pg.start()
    except Exception as e:  # sem daemon do Docker
        pytest.skip(f"Docker indisponível ({e.__class__.__name__}); defina TEST_DATABASE_URL")
    try:
        yield pg.get_connection_url()
    finally:
        pg.stop()


@pytest.fixture(scope="session")
def db_url(admin_url):
    nome = f"sbdg_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(nome)))
    url = make_conninfo(admin_url, dbname=nome)
    with psycopg.connect(url, autocommit=True) as conn:
        for arquivo in INIT:  # na ordem 01..04, como o entrypoint do postgis/postgis
            conn.execute(arquivo.read_text(encoding="utf-8"))
        conn.execute(MUNDO.read_text(encoding="utf-8"))
    yield url
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(nome)))


@pytest.fixture()
def conn(db_url):
    """Conexão do teste; tudo é desfeito (rollback) ao final."""
    with psycopg.connect(db_url, row_factory=psycopg.rows.dict_row) as c:
        yield c
        c.rollback()


@pytest.fixture(scope="session")
def client(db_url):
    os.environ["DATABASE_URL"] = db_url  # antes de importar app.db (o pool lê na importação)
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture(scope="session")
def ids(db_url):
    """Ids por nome das entidades do mini-mundo."""
    with psycopg.connect(db_url) as c:
        r = {}
        for tabela in ("municipio", "bairro", "area_policial", "unidade_policial"):
            r.update({n: i for i, n in c.execute(f"SELECT id, nome FROM {tabela}")})
        return r


def ponto(lon, lat):
    return f"ST_SetSRID(ST_MakePoint({lon}, {lat}), 4674)"


# Pontos de referência do mini-mundo
P_SET1 = (-43.98, -19.92)    # setor SET1 -> unidade U1
P_SET3 = (-43.92, -19.92)    # setor SET3 -> unidade U2
P_SET2 = (-43.96, -19.95)    # SET2 não tem unidade -> KNN geral (U1)
P_M2 = (-43.82, -19.95)      # M2 sem área policial -> KNN geral (U3)
P_FORA = (-46.60, -23.50)    # fora da RMBH


@pytest.fixture(scope="session")
def dados(db_url, ids):
    """Ocorrências fixas usadas pelos testes de API (26 no total) e o maior id (base para limpeza)."""
    base = [  # (lon, lat, tipo_id, status, data_hora)
        (*P_SET1, 1, "aberta", "2026-05-01T10:00:00-03:00"),              # A
        (-43.981, -19.92, 6, "encerrada", "2026-05-02T23:00:00-03:00"),   # B
        (*P_SET3, 6, "aberta", "2026-05-03T02:00:00-03:00"),              # C
        (*P_M2, 3, "em_atendimento", "2026-05-03T15:00:00-03:00"),        # D
        (*P_SET2, 10, "aberta", "2026-06-01T08:00:00-03:00"),             # E
        (-43.9901, -19.95, 2, "aberta", "2026-05-04T09:00:00-03:00"),     # F (~100 m da U1)
    ]
    # 20 pontos a ~10 m uns dos outros: um hotspot (DBSCAN eps 300 m, minpts 15)
    base += [(-43.92 + i * 0.00005, -19.97, 6, "aberta", "2026-05-10T12:00:00-03:00") for i in range(20)]
    with psycopg.connect(db_url) as c:
        for lon, lat, tipo, status, quando in base:
            c.execute(f"INSERT INTO ocorrencia (tipo_id, status, data_hora, geom) VALUES (%s, %s, %s, {ponto(lon, lat)})",
                      [tipo, status, quando])
        return c.execute("SELECT max(id) FROM ocorrencia").fetchone()[0]


@pytest.fixture()
def limpo(client, db_url, dados):
    """Apaga o que o teste criou (ids acima da carga fixa)."""
    yield dados
    with psycopg.connect(db_url) as c:
        c.execute("DELETE FROM ocorrencia WHERE id > %s", [dados])
