"""CRUD de ocorrências e importação de CSV com validação espacial pelo banco."""
import csv
import io
import math
from datetime import datetime

import psycopg
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response

from app.db import (
    PROPS_OCORRENCIA,
    feature_sql,
    featurecollection_sql,
    fetch_json,
    json_unico,
    pool,
)
from app.filtros import STATUS_VALIDOS, Filtros, clausula, clausula_municipio, filtros_query, juntar
from app.schemas import OcorrenciaAtualizar, OcorrenciaCriar

router = APIRouter(prefix="/api/ocorrencias", tags=["ocorrencias"])

# Ponto (lon, lat) em 4326 -> armazenamento em 4674 (SIRGAS 2000).
SQL_INSERIR = """
    INSERT INTO ocorrencia (tipo_id, data_hora, status, descricao, geom)
    VALUES (%(tipo_id)s,
            COALESCE(%(data_hora)s::timestamptz, now()),
            COALESCE(%(status)s::text, 'aberta'),
            %(descricao)s,
            ST_Transform(ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326), 4674))
    RETURNING id
"""

SQL_FEATURE_POR_ID = f"""
    SELECT {PROPS_OCORRENCIA}, ST_Transform(o.geom, 4326) AS geom
      FROM vw_ocorrencia_detalhe o
     WHERE o.id = %(id)s
"""


def _motivo(exc: Exception) -> str:
    diag = getattr(exc, "diag", None)
    if diag is not None and diag.message_primary:
        return diag.message_primary
    return str(exc).strip().splitlines()[0] if str(exc).strip() else exc.__class__.__name__


@router.get("")
def listar(
    f: Filtros = Depends(filtros_query),
    limite: int = Query(10000, ge=1, le=50000),
):
    cond, p = juntar(clausula(f, "o"), clausula_municipio(f, "o.municipio_id"))
    p["limite"] = limite
    sql = featurecollection_sql(f"""
        SELECT {PROPS_OCORRENCIA}, ST_Transform(o.geom, 4326) AS geom
          FROM vw_ocorrencia_detalhe o
         WHERE {cond}
         ORDER BY o.data_hora DESC
         LIMIT %(limite)s""")
    return fetch_json(sql, p)


@router.post("/importar")
def importar(arquivo: UploadFile = File(...)):
    bruto = arquivo.file.read()
    try:
        texto = bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=422, detail="Arquivo deve estar em UTF-8")

    # Separador: ';' (Excel pt-BR) ou ','. Com ';', lat/lon podem usar vírgula decimal.
    primeira = next((l for l in texto.splitlines() if l.strip()), "")
    separador = ";" if primeira.count(";") > primeira.count(",") else ","
    leitor = csv.DictReader(io.StringIO(texto), delimiter=separador)
    if leitor.fieldnames is None:
        raise HTTPException(status_code=422, detail="Arquivo CSV vazio")
    cabecalho = [c.strip().lower() for c in leitor.fieldnames]
    leitor.fieldnames = cabecalho
    faltando = {"lat", "lon", "tipo", "data_hora"} - set(cabecalho)
    if faltando:
        raise HTTPException(
            status_code=422,
            detail=f"Cabeçalho sem as colunas obrigatórias: {', '.join(sorted(faltando))}",
        )

    inseridas = 0
    rejeitadas: list[dict] = []
    with pool.connection() as conn:
        # Tipos por id e por nome (case-insensitive), carregados uma vez.
        ids = set()
        nomes = {}
        for linha in conn.execute("SELECT id, nome FROM tipo_ocorrencia").fetchall():
            ids.add(linha["id"])
            nomes[linha["nome"].lower()] = linha["id"]

        with conn.transaction():  # transação externa; cada linha vira SAVEPOINT abaixo
            for linha in leitor:
                numero = leitor.line_num  # linha 1 = cabeçalho
                try:
                    dados = _preparar_linha(linha, ids, nomes, virgula_decimal=separador == ";")
                    with conn.transaction():  # SAVEPOINT: rejeição não aborta as demais
                        conn.execute(SQL_INSERIR, dados)
                    inseridas += 1
                except ValueError as exc:
                    rejeitadas.append({"linha": numero, "motivo": str(exc)})
                except psycopg.Error as exc:
                    rejeitadas.append({"linha": numero, "motivo": _motivo(exc)})

    return {"inseridas": inseridas, "rejeitadas": rejeitadas}


def _preparar_linha(linha: dict, ids: set, nomes: dict, virgula_decimal: bool = False) -> dict:
    """Valida os campos de uma linha do CSV; levanta ValueError com o motivo."""
    if None in linha:
        raise ValueError("linha com mais colunas que o cabeçalho (coloque entre aspas os textos com o separador)")
    if any(v is None for v in linha.values()):
        raise ValueError("linha com menos colunas que o cabeçalho")

    def numero(campo: str) -> float:
        texto = (linha.get(campo) or "").strip()
        return float(texto.replace(",", ".") if virgula_decimal else texto)

    try:
        lat, lon = numero("lat"), numero("lon")
    except ValueError:
        raise ValueError("lat/lon devem ser números")
    if not (math.isfinite(lat) and math.isfinite(lon)) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("coordenadas fora do intervalo válido")

    texto_tipo = (linha.get("tipo") or "").strip()
    if texto_tipo.isdigit() and int(texto_tipo) in ids:
        tipo_id = int(texto_tipo)
    elif texto_tipo.lower() in nomes:
        tipo_id = nomes[texto_tipo.lower()]
    else:
        raise ValueError(f"tipo desconhecido: '{texto_tipo}'")

    bruto_data = (linha.get("data_hora") or "").strip()
    data_hora = None
    if bruto_data:
        try:
            data_hora = datetime.fromisoformat(bruto_data)
        except ValueError:
            raise ValueError(f"data_hora inválida: '{bruto_data}' (use ISO 8601)")

    status = (linha.get("status") or "").strip() or None
    if status is not None and status not in STATUS_VALIDOS:
        raise ValueError(f"status inválido: '{status}'")

    return {
        "tipo_id": tipo_id,
        "data_hora": data_hora,
        "status": status,
        "descricao": (linha.get("descricao") or "").strip() or None,
        "lat": lat,
        "lon": lon,
    }


@router.get("/{oid}")
def detalhe(oid: int):
    feature = fetch_json(feature_sql(SQL_FEATURE_POR_ID), {"id": oid})
    if feature is None:
        raise HTTPException(status_code=404, detail="Ocorrência não encontrada")
    return feature


@router.post("", status_code=201)
def criar(corpo: OcorrenciaCriar):
    params = {
        "tipo_id": corpo.tipo_id,
        "data_hora": corpo.data_hora,
        "status": corpo.status,
        "descricao": corpo.descricao,
        "lat": corpo.lat,
        "lon": corpo.lon,
    }
    with pool.connection() as conn:
        novo_id = conn.execute(SQL_INSERIR, params).fetchone()["id"]
        # Trigger fn_ocorrencia_valida já atribuiu a unidade; lê a Feature na mesma transação.
        return json_unico(conn, feature_sql(SQL_FEATURE_POR_ID), {"id": novo_id})


@router.patch("/{oid}")
def atualizar(oid: int, corpo: OcorrenciaAtualizar):
    dados = corpo.model_dump(exclude_unset=True)
    sets: list[str] = []
    params: dict = {"id": oid}

    for campo in ("status", "descricao", "tipo_id"):
        if campo in dados:
            sets.append(f"{campo} = %({campo})s")
            params[campo] = dados[campo]
    if dados.get("lat") is not None:
        # Mover o ponto: o trigger reatribui a unidade se ela não foi trocada explicitamente.
        sets.append("geom = ST_Transform(ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326), 4674)")
        params["lat"] = dados["lat"]
        params["lon"] = dados["lon"]

    with pool.connection() as conn:
        if sets:
            atualizado = conn.execute(
                f"UPDATE ocorrencia SET {', '.join(sets)} WHERE id = %(id)s RETURNING id",
                params,
            ).fetchone()
            if atualizado is None:
                raise HTTPException(status_code=404, detail="Ocorrência não encontrada")
        feature = json_unico(conn, feature_sql(SQL_FEATURE_POR_ID), {"id": oid})
        if feature is None:
            raise HTTPException(status_code=404, detail="Ocorrência não encontrada")
        return feature


@router.delete("/{oid}", status_code=204)
def remover(oid: int):
    with pool.connection() as conn:
        apagadas = conn.execute("DELETE FROM ocorrencia WHERE id = %(id)s", {"id": oid}).rowcount
    if apagadas == 0:
        raise HTTPException(status_code=404, detail="Ocorrência não encontrada")
    return Response(status_code=204)
