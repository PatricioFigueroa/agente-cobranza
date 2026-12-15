from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

from .compliance import en_utc
from .models import Canal, EstadoDeuda, EstadoPromesa, Rol


FechaUTC = Annotated[datetime, AfterValidator(en_utc)]


class Salud(BaseModel):
    ok: bool
    llm: Literal["claude", "guionado"]


class Registro(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int


class DeudorResumen(Registro):
    nombre: str
    rut: str
    saldo_total: int
    dias_mora_max: int
    estado: EstadoDeuda


class DeudaDetalle(Registro):
    acreedor: str
    producto: str
    monto_original: int
    saldo: int
    cuota_minima: int
    vencimiento: date
    dias_mora: int
    estado: EstadoDeuda


class GestionDetalle(Registro):
    canal: Canal
    creada_en: FechaUTC
    resultado: str


class PromesaDetalle(Registro):
    deuda_id: int
    monto: int
    fecha_compromiso: date
    estado: EstadoPromesa


class LinkDetalle(Registro):
    deuda_id: int
    monto: int
    url: str
    creado_en: FechaUTC


class DeudorDetalle(DeudorResumen):
    telefono: str
    derivada: bool
    deudas: list[DeudaDetalle]
    gestiones: list[GestionDetalle]
    promesas: list[PromesaDetalle]
    links: list[LinkDetalle]


class GestionEntrada(BaseModel):
    canal: Canal


class ConversacionEntrada(BaseModel):
    texto: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class Accion(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    tipo: Literal["consulta", "link_pago", "promesa", "derivacion", "bloqueo_guardrail"]
    detalle: str


class MensajeDetalle(Registro):
    rol: Rol
    texto: str
    acciones: list[Accion] = []
    creado_en: FechaUTC


class TurnoDetalle(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    respuesta: MensajeDetalle
    acciones: list[Accion]
    derivado: bool


class SesionOperador(BaseModel):
    rol: Literal["operador", "lectura"]
    autenticacion_requerida: bool


class ConteosCartera(BaseModel):
    total_deudores: int
    saldo_total: int
    deudores_por_estado: dict[EstadoDeuda, int]
    derivadas: int
    promesas_vigentes: int
    gestiones: int


class ResumenCartera(ConteosCartera):
    informes_disponibles: bool


class InformeCartera(BaseModel):
    id: UUID
    estado: Literal["pendiente", "completado", "fallido"]
    resumen: ConteosCartera | None = None
