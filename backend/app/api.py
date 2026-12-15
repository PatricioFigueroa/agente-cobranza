from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from .agent.loop import responder
from .auth import Identidad, autenticar, exigir_operador
from .cartera import contar_cartera, estado_deudor
from .compliance import SANTIAGO, evaluar_gestion
from .config import modo_llm, redis_url
from .db import get_session
from .informes import ColaNoDisponible, cola_informes, consultar, encolar
from .models import Deuda, Deudor, EstadoDeuda, Gestion, Mensaje, ahora_utc
from .schemas import (
    ConversacionEntrada,
    DeudaDetalle,
    DeudorDetalle,
    DeudorResumen,
    GestionDetalle,
    GestionEntrada,
    InformeCartera,
    MensajeDetalle,
    ResumenCartera,
    Salud,
    SesionOperador,
    TurnoDetalle,
)
from .telemetria import traza


# La telemetría usa la plantilla de la ruta original que FastAPI guarda en el scope.
router = APIRouter(prefix="/api")
Sesion = Annotated[Session, Depends(get_session)]
LECTURA = [Depends(autenticar)]
ESCRITURA = [Depends(exigir_operador)]


def dias_mora(deuda: Deuda, hoy: date) -> int:
    if deuda.estado == EstadoDeuda.pagada:
        return 0
    return max(0, (hoy - deuda.vencimiento).days)


def enmascarar_rut(rut: str) -> str:
    cuerpo = rut.partition("-")[0].replace(".", "")
    prefijo = cuerpo[:-3]
    return f"{prefijo[:-3]}.{prefijo[-3:]}.***-*" if len(prefijo) > 3 else f"{prefijo}.***-*"


def resumir(deudor: Deudor, hoy: date, estado: EstadoDeuda) -> DeudorResumen:
    return DeudorResumen(
        id=deudor.id,
        nombre=deudor.nombre,
        rut=enmascarar_rut(deudor.rut),
        saldo_total=sum(deuda.saldo for deuda in deudor.deudas),
        dias_mora_max=max((dias_mora(deuda, hoy) for deuda in deudor.deudas), default=0),
        estado=estado,
    )


@router.get("/health")
def health() -> Salud:
    return Salud(ok=True, llm=modo_llm())


@router.get("/sesion")
def sesion_actual(identidad: Identidad) -> SesionOperador:
    return identidad


@router.get("/cartera/resumen", dependencies=LECTURA)
def resumen_cartera(session: Sesion) -> ResumenCartera:
    resumen = contar_cartera(session)
    return ResumenCartera(**resumen.model_dump(), informes_disponibles=bool(redis_url()))


@router.post("/cartera/informes", dependencies=ESCRITURA, status_code=status.HTTP_202_ACCEPTED)
def solicitar_informe() -> InformeCartera:
    try:
        with cola_informes() as conexion:
            return encolar(conexion)
    except ColaNoDisponible as error:
        raise HTTPException(503, str(error)) from None


@router.get("/cartera/informes/{informe_id}", dependencies=LECTURA)
def estado_informe(informe_id: UUID) -> InformeCartera:
    try:
        with cola_informes() as conexion:
            informe = consultar(conexion, informe_id)
    except ColaNoDisponible as error:
        raise HTTPException(503, str(error)) from None
    if informe is None:
        raise HTTPException(404, "No se encontró el informe o ya venció.")
    return informe


@router.get("/deudores", dependencies=LECTURA)
def listar_deudores(session: Sesion, estado: EstadoDeuda | None = None) -> list[DeudorResumen]:
    deudores = session.scalars(select(Deudor).options(selectinload(Deudor.deudas)).order_by(Deudor.id))
    hoy = ahora_utc().astimezone(SANTIAGO).date()
    resultado = []
    for deudor in deudores:
        estado_actual = estado_deudor(deudor)
        if estado is None or estado == estado_actual:
            resultado.append(resumir(deudor, hoy, estado_actual))
    return resultado


@router.get("/deudores/{deudor_id}", dependencies=LECTURA)
def detalle_deudor(deudor_id: int, session: Sesion) -> DeudorDetalle:
    deudor = session.get(
        Deudor, deudor_id,
        options=[
            selectinload(Deudor.deudas).selectinload(Deuda.promesas),
            selectinload(Deudor.deudas).selectinload(Deuda.links),
            selectinload(Deudor.gestiones),
        ],
    )
    if deudor is None:
        raise HTTPException(status_code=404, detail="No se encontró al deudor.")

    hoy = ahora_utc().astimezone(SANTIAGO).date()
    resumen = resumir(deudor, hoy, estado_deudor(deudor))
    telefono = deudor.telefono
    telefono = "*" * (len(telefono) - 4) + telefono[-4:] if len(telefono) > 4 else "*" * len(telefono)
    return DeudorDetalle(
        **resumen.model_dump(),
        telefono=telefono,
        derivada=deudor.derivada,
        deudas=[
            DeudaDetalle(
                id=deuda.id,
                acreedor=deuda.acreedor,
                producto=deuda.producto,
                monto_original=deuda.monto_original,
                saldo=deuda.saldo,
                cuota_minima=deuda.cuota_minima,
                vencimiento=deuda.vencimiento,
                dias_mora=dias_mora(deuda, hoy),
                estado=deuda.estado,
            )
            for deuda in deudor.deudas
        ],
        gestiones=deudor.gestiones,
        promesas=[promesa for deuda in deudor.deudas for promesa in deuda.promesas],
        links=[link for deuda in deudor.deudas for link in deuda.links],
    )


@router.post(
    "/deudores/{deudor_id}/gestiones", dependencies=ESCRITURA,
    status_code=status.HTTP_201_CREATED, response_model=GestionDetalle,
)
def registrar_gestion(deudor_id: int, entrada: GestionEntrada, session: Sesion) -> Gestion:
    # Serializa la revisión y el registro para que dos solicitudes no excedan el límite.
    if session.get_bind().dialect.name == "sqlite":
        session.execute(text("BEGIN IMMEDIATE"))
    deudor = session.get(Deudor, deudor_id, with_for_update=True)
    if deudor is None:
        raise HTTPException(status_code=404, detail="No se encontró al deudor.")

    ahora = ahora_utc()
    decision = evaluar_gestion(entrada.canal, ahora, deudor.gestiones, estado_deudor(deudor))
    if not decision.permitida:
        raise HTTPException(status_code=409, detail={"codigo": decision.codigo, "motivo": decision.motivo})

    # El destinatario se fija al titular, única identidad de contacto en el modelo.
    gestion = Gestion(deudor_id=deudor.id, canal=entrada.canal, creada_en=ahora)
    session.add(gestion)
    session.commit()
    return gestion


@router.get("/deudores/{deudor_id}/conversacion", dependencies=LECTURA, response_model=list[MensajeDetalle])
def leer_conversacion(deudor_id: int, session: Sesion) -> list[Mensaje]:
    if session.get(Deudor, deudor_id) is None:
        raise HTTPException(status_code=404, detail="No se encontró al deudor.")
    mensajes = select(Mensaje).where(Mensaje.deudor_id == deudor_id).order_by(Mensaje.creado_en, Mensaje.id)
    return list(session.scalars(mensajes))


@router.post("/deudores/{deudor_id}/conversacion", dependencies=ESCRITURA)
def responder_conversacion(
    deudor_id: int, entrada: ConversacionEntrada, session: Sesion, request: Request,
) -> TurnoDetalle:
    trazador = getattr(request.app.state, "trazador", None)
    with traza(trazador, "cobranza.turno") as span:
        try:
            resultado = responder(session, deudor_id, entrada.texto)
        except LookupError as error:
            raise HTTPException(status_code=404, detail="No se encontró al deudor.") from error
        turno = TurnoDetalle.model_validate(resultado)
        if span is not None:
            tipos = {accion.tipo for accion in turno.acciones}
            span.set_attribute("cobranza.llm.modo", modo_llm())
            span.set_attribute("cobranza.turno.acciones", len(turno.acciones))
            span.set_attribute("cobranza.turno.derivado", turno.derivado)
            span.set_attribute("cobranza.turno.bloqueado", "bloqueo_guardrail" in tipos)
        return turno
