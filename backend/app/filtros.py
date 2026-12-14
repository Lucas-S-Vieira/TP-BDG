"""FILTROS do docs/API.md -> cláusula SQL parametrizada.

Todas as condições usam parâmetros nomeados (%(f_...)s); nenhum valor do
usuário é concatenado no SQL. As cláusulas referenciam o alias informado
(por padrão "o", a view vw_ocorrencia_detalhe).
"""
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from fastapi import HTTPException, Query

FUSO = "America/Sao_Paulo"
STATUS_VALIDOS = ("aberta", "em_atendimento", "encerrada")


def _erro(mensagem: str) -> HTTPException:
    return HTTPException(status_code=422, detail=mensagem)


def _parse_data(valor: str | None, campo: str) -> datetime | None:
    if valor is None or valor.strip() == "":
        return None
    try:
        return datetime.fromisoformat(valor.strip())
    except ValueError:
        raise _erro(f"Data inválida em '{campo}' (use ISO 8601, ex.: 2026-05-01)")


def _parse_bbox(valor: str) -> tuple[float, float, float, float]:
    partes = valor.split(",")
    if len(partes) != 4:
        raise _erro("bbox deve ser 'minLon,minLat,maxLon,maxLat'")
    try:
        minx, miny, maxx, maxy = (float(p) for p in partes)
    except ValueError:
        raise _erro("bbox deve conter 4 números")
    if not all(math.isfinite(v) for v in (minx, miny, maxx, maxy)):
        raise _erro("bbox deve conter 4 números finitos")
    if minx > maxx or miny > maxy:
        raise _erro("bbox com mínimo maior que máximo")
    return minx, miny, maxx, maxy


@dataclass
class Filtros:
    tipo: list[int] = field(default_factory=list)
    status: list[str] = field(default_factory=list)
    de: datetime | None = None
    ate: datetime | None = None
    ate_exclusivo: bool = False  # True quando 'ate' é só data: vale o dia inteiro
    hora_de: int | None = None
    hora_ate: int | None = None
    municipio_id: int | None = None
    bbox: tuple[float, float, float, float] | None = None

    @classmethod
    def criar(
        cls,
        tipo=None,
        status=None,
        de: str | None = None,
        ate: str | None = None,
        hora_de: int | None = None,
        hora_ate: int | None = None,
        municipio_id: int | None = None,
        bbox: str | None = None,
    ) -> "Filtros":
        tipos = [] if tipo is None else ([tipo] if isinstance(tipo, int) else list(tipo))
        status_l = [] if status is None else ([status] if isinstance(status, str) else list(status))
        for s in status_l:
            if s not in STATUS_VALIDOS:
                raise _erro(f"status inválido: '{s}'")
        for valor, nome in ((hora_de, "hora_de"), (hora_ate, "hora_ate")):
            if valor is not None and not 0 <= valor <= 23:
                raise _erro(f"{nome} deve estar entre 0 e 23")

        data_de = _parse_data(de, "de")
        data_ate = _parse_data(ate, "ate")
        exclusivo = False
        if data_ate is not None and ate is not None and len(ate.strip()) == 10:
            # Data sem hora: inclui o dia inteiro (limite superior exclusivo no dia seguinte).
            data_ate = data_ate + timedelta(days=1)
            exclusivo = True

        return cls(
            tipo=tipos,
            status=status_l,
            de=data_de,
            ate=data_ate,
            ate_exclusivo=exclusivo,
            hora_de=hora_de,
            hora_ate=hora_ate,
            municipio_id=municipio_id,
            bbox=_parse_bbox(bbox) if bbox else None,
        )


def filtros_query(
    tipo: list[int] | None = Query(None),
    status: list[str] | None = Query(None),
    de: str | None = None,
    ate: str | None = None,
    hora_de: int | None = Query(None, ge=0, le=23),
    hora_ate: int | None = Query(None, ge=0, le=23),
    municipio_id: int | None = None,
    bbox: str | None = None,
) -> Filtros:
    """Dependência FastAPI: lê os FILTROS da querystring."""
    return Filtros.criar(
        tipo=tipo,
        status=status,
        de=de,
        ate=ate,
        hora_de=hora_de,
        hora_ate=hora_ate,
        municipio_id=municipio_id,
        bbox=bbox,
    )


def clausula(f: Filtros, a: str = "o") -> tuple[str, dict]:
    """Condições sobre colunas de ocorrencia/vw_ocorrencia_detalhe (exceto município)."""
    conds: list[str] = []
    p: dict = {}

    if f.tipo:
        conds.append(f"{a}.tipo_id = ANY(%(f_tipo)s::int[])")
        p["f_tipo"] = f.tipo
    if f.status:
        conds.append(f"{a}.status = ANY(%(f_status)s::text[])")
        p["f_status"] = f.status
    if f.de is not None:
        conds.append(f"{a}.data_hora >= %(f_de)s")
        p["f_de"] = f.de
    if f.ate is not None:
        operador = "<" if f.ate_exclusivo else "<="
        conds.append(f"{a}.data_hora {operador} %(f_ate)s")
        p["f_ate"] = f.ate

    if f.hora_de is not None or f.hora_ate is not None:
        # Hora do dia no fuso local (America/Sao_Paulo).
        hora = f"EXTRACT(HOUR FROM {a}.data_hora AT TIME ZONE '{FUSO}')"
        if f.hora_de is not None and f.hora_ate is not None:
            if f.hora_de <= f.hora_ate:
                conds.append(f"{hora} BETWEEN %(f_hora_de)s AND %(f_hora_ate)s")
            else:
                # Faixa cruza a meia-noite: ex. 22h a 5h.
                conds.append(f"({hora} >= %(f_hora_de)s OR {hora} <= %(f_hora_ate)s)")
        elif f.hora_de is not None:
            conds.append(f"{hora} >= %(f_hora_de)s")
        else:
            conds.append(f"{hora} <= %(f_hora_ate)s")
        p["f_hora_de"] = f.hora_de
        p["f_hora_ate"] = f.hora_ate

    if f.bbox is not None:
        # Índice GIST via operador && contra o envelope transformado para 4674.
        conds.append(
            f"{a}.geom && ST_Transform(ST_MakeEnvelope(%(f_minx)s, %(f_miny)s, "
            f"%(f_maxx)s, %(f_maxy)s, 4326), 4674)"
        )
        p.update(f_minx=f.bbox[0], f_miny=f.bbox[1], f_maxx=f.bbox[2], f_maxy=f.bbox[3])

    return (" AND ".join(conds) or "TRUE"), p


def clausula_municipio(f: Filtros, coluna: str) -> tuple[str, dict]:
    """Filtro de município sobre a coluna informada (ex.: 'o.municipio_id' ou 'b.municipio_id')."""
    if f.municipio_id is None:
        return "TRUE", {}
    return f"{coluna} = %(f_municipio)s", {"f_municipio": f.municipio_id}


def juntar(*pares: tuple[str, dict]) -> tuple[str, dict]:
    """Combina cláusulas (sql, params) com AND."""
    sqls = [s for s, _ in pares if s != "TRUE"]
    params: dict = {}
    for _, p in pares:
        params.update(p)
    return (" AND ".join(sqls) or "TRUE"), params
