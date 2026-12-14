"""Aplicação FastAPI: API em /api e frontend estático na raiz."""
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg.errors as pgerr

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.db import fetch_json, pool
from app.routers import camadas, consultas, estatisticas, ocorrencias

RAIZ = Path(__file__).resolve().parents[2]
FRONTEND_DIR = os.getenv("FRONTEND_DIR", str(RAIZ / "frontend"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open(wait=True, timeout=60.0)
    yield
    pool.close()


app = FastAPI(title="SBDG Ocorrências RMBH", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _mensagem_banco(exc) -> str:
    """Mensagem primária do RAISE/CHECK do banco (a mesma que o trigger definiu)."""
    diag = getattr(exc, "diag", None)
    if isinstance(exc, pgerr.ForeignKeyViolation):
        achado = re.match(r"^[a-z]+_(.+)_fkey$", (diag.constraint_name or "") if diag is not None else "")
        campo = f" ({achado.group(1)})" if achado else ""
        return f"Referência inexistente{campo}: o registro relacionado não foi encontrado"
    if diag is not None and diag.message_primary:
        return diag.message_primary
    return str(exc).strip()


# Erros de integridade/validação disparados pelos triggers e constraints -> 422.
async def _erro_banco(request: Request, exc: Exception):
    return JSONResponse(status_code=422, content={"detail": _mensagem_banco(exc)})


for _classe in (pgerr.CheckViolation, pgerr.RaiseException, pgerr.ForeignKeyViolation, pgerr.DataError):
    app.add_exception_handler(_classe, _erro_banco)


# Nomes internos de parâmetros -> nome legível na mensagem
NOMES_CAMPO = {"oid": "id"}


def _traduzir(erro: dict) -> str:
    """Mensagem do Pydantic em português (cai no texto original para tipos não mapeados)."""
    tipo, ctx = erro.get("type", ""), erro.get("ctx") or {}
    if tipo == "missing":
        return "campo obrigatório"
    if tipo in ("int_parsing", "int_parsing_size", "int_type"):
        return "deve ser um número inteiro"
    if tipo in ("float_parsing", "float_type"):
        return "deve ser um número"
    if tipo == "finite_number":
        return "deve ser um número finito"
    for chave, texto in (("less_than_equal", "deve ser menor ou igual a {v}"),
                         ("less_than", "deve ser menor que {v}"),
                         ("greater_than_equal", "deve ser maior ou igual a {v}"),
                         ("greater_than", "deve ser maior que {v}")):
        if tipo == chave:
            return texto.format(v=next(iter(ctx.values()), ""))
    if tipo == "literal_error":
        return "valor inválido; use um de: " + str(ctx.get("expected", "")).replace("'", "").replace(" or ", ", ")
    if tipo in ("json_invalid", "json_type"):
        return "JSON inválido"
    if tipo in ("datetime_parsing", "datetime_from_date_parsing", "datetime_type"):
        return "data/hora inválida (use ISO 8601)"
    return erro["msg"].removeprefix("Value error, ")


@app.exception_handler(RequestValidationError)
async def _erro_validacao(request: Request, exc: RequestValidationError):
    """Erros de validação no formato do contrato: {"detail": "mensagem"}."""
    partes = []
    for erro in exc.errors():
        campo = ".".join(NOMES_CAMPO.get(str(p), str(p)) for p in erro["loc"] if p not in ("body", "query", "path"))
        mensagem = _traduzir(erro)
        partes.append(f"{campo}: {mensagem}" if campo else mensagem)
    return JSONResponse(status_code=422, content={"detail": "; ".join(partes)})


@app.get("/api/health")
def health():
    return {"status": "ok", "ocorrencias": fetch_json("SELECT COUNT(*) AS n FROM ocorrencia")}


app.include_router(camadas.router)
app.include_router(ocorrencias.router)
app.include_router(consultas.router)
app.include_router(estatisticas.router)

# Deve ser o último: serve o frontend na raiz sem interceptar as rotas /api.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True, check_dir=False), name="frontend")
