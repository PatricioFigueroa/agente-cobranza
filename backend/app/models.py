from datetime import date, datetime, timezone
from enum import StrEnum

from sqlalchemy import JSON, Boolean, Date, DateTime, Enum, ForeignKey, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


class EstadoDeuda(StrEnum):
    al_dia = "al_dia"
    morosa = "morosa"
    en_juicio = "en_juicio"
    concursal = "concursal"
    pagada = "pagada"


class Canal(StrEnum):
    llamada = "llamada"
    visita = "visita"
    sms = "sms"
    email = "email"
    whatsapp = "whatsapp"


class EstadoPromesa(StrEnum):
    vigente = "vigente"
    cumplida = "cumplida"
    incumplida = "incumplida"
    reemplazada = "reemplazada"


class Rol(StrEnum):
    deudor = "deudor"
    agente = "agente"
    sistema = "sistema"


def _enum(cls):
    # Guarda el valor como VARCHAR: portable entre SQLite y Postgres, sin tipos ENUM nativos.
    return Enum(cls, native_enum=False, length=20, values_callable=lambda e: [m.value for m in e])


class Deudor(Base):
    __tablename__ = "deudores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nombre: Mapped[str] = mapped_column(String(120))
    rut: Mapped[str] = mapped_column(String(12), unique=True)  # formato 12345678-9
    telefono: Mapped[str] = mapped_column(String(20))
    email: Mapped[str] = mapped_column(String(120))
    derivada: Mapped[bool] = mapped_column(Boolean, default=False)  # conversación tomada por un humano

    deudas: Mapped[list["Deuda"]] = relationship(back_populates="deudor", order_by="Deuda.id")
    gestiones: Mapped[list["Gestion"]] = relationship(back_populates="deudor", order_by="Gestion.creada_en")
    mensajes: Mapped[list["Mensaje"]] = relationship(back_populates="deudor", order_by="Mensaje.creado_en")


class Deuda(Base):
    __tablename__ = "deudas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    deudor_id: Mapped[int] = mapped_column(ForeignKey("deudores.id"), index=True)
    acreedor: Mapped[str] = mapped_column(String(80))
    producto: Mapped[str] = mapped_column(String(80))
    monto_original: Mapped[int] = mapped_column(Integer)
    saldo: Mapped[int] = mapped_column(Integer)
    cuota_minima: Mapped[int] = mapped_column(Integer)
    vencimiento: Mapped[date] = mapped_column(Date)
    estado: Mapped[EstadoDeuda] = mapped_column(_enum(EstadoDeuda), default=EstadoDeuda.morosa)

    deudor: Mapped[Deudor] = relationship(back_populates="deudas")
    promesas: Mapped[list["Promesa"]] = relationship(back_populates="deuda", order_by="Promesa.id")
    links: Mapped[list["LinkPago"]] = relationship(back_populates="deuda", order_by="LinkPago.id")


class Gestion(Base):
    """Contacto saliente iniciado por la empresa. Se guarda para auditar frecuencia (art. 37 Ley 19.496)."""

    __tablename__ = "gestiones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    deudor_id: Mapped[int] = mapped_column(ForeignKey("deudores.id"), index=True)
    canal: Mapped[Canal] = mapped_column(_enum(Canal))
    creada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora_utc)
    resultado: Mapped[str] = mapped_column(String(200), default="registrada")  # la demo no envía nada: solo registra la gestión

    deudor: Mapped[Deudor] = relationship(back_populates="gestiones")


class Promesa(Base):
    __tablename__ = "promesas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    deuda_id: Mapped[int] = mapped_column(ForeignKey("deudas.id"), index=True)
    monto: Mapped[int] = mapped_column(Integer)
    fecha_compromiso: Mapped[date] = mapped_column(Date)
    estado: Mapped[EstadoPromesa] = mapped_column(_enum(EstadoPromesa), default=EstadoPromesa.vigente)
    creada_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora_utc)

    deuda: Mapped[Deuda] = relationship(back_populates="promesas")


class LinkPago(Base):
    __tablename__ = "links_pago"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    deuda_id: Mapped[int] = mapped_column(ForeignKey("deudas.id"), index=True)
    monto: Mapped[int] = mapped_column(Integer)
    token: Mapped[str] = mapped_column(String(40), unique=True)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora_utc)

    deuda: Mapped[Deuda] = relationship(back_populates="links")

    @property
    def url(self) -> str:
        return f"https://pagos.demo/{self.token}"


class Mensaje(Base):
    __tablename__ = "mensajes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    deudor_id: Mapped[int] = mapped_column(ForeignKey("deudores.id"), index=True)
    rol: Mapped[Rol] = mapped_column(_enum(Rol))
    texto: Mapped[str] = mapped_column(Text)
    # Lo que hizo el agente en el turno (consultas, links, bloqueos del guardrail), para auditarlo después.
    acciones: Mapped[list[dict]] = mapped_column(JSON, default=list, server_default=text("'[]'"))
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora_utc)

    deudor: Mapped[Deudor] = relationship(back_populates="mensajes")
