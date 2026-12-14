"""Modelos Pydantic dos corpos de requisição."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

Status = Literal["aberta", "em_atendimento", "encerrada"]


class OcorrenciaCriar(BaseModel):
    tipo_id: int
    data_hora: datetime | None = None
    descricao: str | None = None
    status: Status | None = None
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)


class OcorrenciaAtualizar(BaseModel):
    status: Status | None = None
    descricao: str | None = None
    tipo_id: int | None = None
    lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    lon: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)

    @model_validator(mode="after")
    def _valida(self):
        if (self.lat is None) != (self.lon is None):
            raise ValueError("lat e lon devem ser informados juntos")
        if "tipo_id" in self.model_fields_set and self.tipo_id is None:
            raise ValueError("tipo_id não pode ser nulo")
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("status não pode ser nulo")
        return self


class PoligonoConsulta(BaseModel):
    geometry: dict
    tipo: int | list[int] | None = None
    status: str | list[str] | None = None
    de: str | None = None
    ate: str | None = None
    hora_de: int | None = Field(default=None, ge=0, le=23)
    hora_ate: int | None = Field(default=None, ge=0, le=23)
    municipio_id: int | None = None
