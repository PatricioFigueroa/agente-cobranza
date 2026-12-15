import json
from dataclasses import asdict, dataclass
from datetime import timezone
from itertools import dropwhile

import anthropic
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from app.models import Deudor, Mensaje, Rol

from .llm import ErrorProveedorLLM, LLM, obtener_llm
from .prompts import MENSAJE_DERIVADO
from .respuestas import ErrorRespuesta, ResultadoHerramienta, renderizar_respuesta
from .tools import ErrorHerramienta, Herramientas

RESPUESTA_SEGURA = "No pude confirmar la información. Puede volver a intentarlo o solicitar atención de un ejecutivo."
ACCIONES_HERRAMIENTA = {
    "consultar_deudas": ("consulta", "Se consultaron las deudas del titular."),
    "generar_link_pago": ("link_pago", "Se generó un enlace de pago."),
    "registrar_promesa": ("promesa", "Se registró un compromiso de pago."),
    "derivar_a_humano": ("derivacion", "Se derivó la conversación a un ejecutivo."),
}


@dataclass
class Accion:
    tipo: str
    detalle: str


@dataclass
class ResultadoTurno:
    respuesta: Mensaje
    acciones: list[Accion]
    derivado: bool
    denegaciones_herramienta: int = 0


def _conversar(session: Session, deudor: Deudor, llm: LLM) -> tuple[str, list[Accion], int]:
    historial = session.scalars(
        select(Mensaje)
        .where(Mensaje.deudor_id == deudor.id)
        .order_by(Mensaje.creado_en.desc(), Mensaje.id.desc())
        .limit(20)
    ).all()
    historial_desde_deudor = dropwhile(lambda mensaje: mensaje.rol != Rol.deudor, reversed(historial))
    mensajes = [
        {"role": "user" if mensaje.rol == Rol.deudor else "assistant", "content": mensaje.texto}
        for mensaje in historial_desde_deudor
    ]
    herramientas = Herramientas(session, deudor)
    acciones = []
    resultados_exitosos = {}
    errores = set()
    referencias = set()
    denegaciones = 0
    respuesta = ""
    motivo_derivacion = None

    for _ in range(6):
        try:
            turno = llm.completar(mensajes)
        except (ErrorProveedorLLM, anthropic.APIStatusError, anthropic.APIConnectionError):
            motivo_derivacion = "El servicio de conversación no estuvo disponible."
            break
        if turno.stop_reason == "refusal":
            motivo_derivacion = "El servicio de conversación no pudo atender la solicitud."
            break
        if turno.stop_reason in {"end_turn", "stop_sequence"}:
            respuesta = "\n".join(b["text"] for b in turno.bloques if b["type"] == "text").strip()
            break
        if turno.stop_reason != "tool_use":
            break

        llamadas = [bloque for bloque in turno.bloques if bloque["type"] == "tool_use"]
        referencias_nuevas = {bloque["id"] for bloque in llamadas}
        if len(referencias_nuevas) != len(llamadas) or referencias_nuevas & referencias:
            acciones.append(Accion("bloqueo_guardrail", "El turno contenía referencias de herramienta duplicadas."))
            return RESPUESTA_SEGURA, acciones, denegaciones
        referencias.update(referencias_nuevas)
        resultados = []
        for bloque in llamadas:
            nombre = bloque["name"]
            try:
                datos = herramientas.ejecutar(nombre, bloque["input"])
            except ErrorHerramienta as error:
                contenido = str(error)
                errores.add(contenido)
                denegaciones += 1
                es_error = True
            else:
                acciones.append(Accion(*ACCIONES_HERRAMIENTA[nombre]))
                resultados_exitosos[bloque["id"]] = ResultadoHerramienta(nombre, datos)
                contenido = json.dumps({**datos, "referencia": bloque["id"]}, ensure_ascii=False)
                es_error = False
            resultados.append({
                "type": "tool_result", "tool_use_id": bloque["id"], "content": contenido, "is_error": es_error,
            })
        if not resultados:
            break
        mensajes.extend([
            {"role": "assistant", "content": turno.bloques},
            {"role": "user", "content": resultados},
        ])

    if motivo_derivacion and not deudor.derivada:
        herramientas.derivar_a_humano(motivo_derivacion)
        acciones.append(Accion("derivacion", motivo_derivacion))
    if deudor.derivada:
        return MENSAJE_DERIVADO, acciones, denegaciones

    if not respuesta and not any(accion.tipo in {"link_pago", "promesa"} for accion in acciones):
        return RESPUESTA_SEGURA, acciones, denegaciones
    try:
        respuesta = renderizar_respuesta(respuesta, resultados_exitosos, errores)
    except ErrorRespuesta as bloqueo:
        acciones.append(Accion("bloqueo_guardrail", str(bloqueo)))
        respuesta = RESPUESTA_SEGURA
    return respuesta, acciones, denegaciones


def responder(session: Session, deudor_id: int, texto: str, llm: LLM | None = None) -> ResultadoTurno:
    try:
        deudor = session.scalar(
            select(Deudor).where(Deudor.id == deudor_id)
            .with_for_update().execution_options(populate_existing=True)
        )
        if deudor is None:
            raise LookupError("No se encontró al deudor.")

        session.add(Mensaje(deudor_id=deudor_id, rol=Rol.deudor, texto=texto))
        session.flush()
        # SQLite ignora FOR UPDATE. Releer el estado tras adquirir el bloqueo de escritura evita usar uno obsoleto.
        session.refresh(deudor, attribute_names=["derivada"])
        denegaciones = 0
        if deudor.derivada:
            salida, acciones, rol = MENSAJE_DERIVADO, [], Rol.sistema
        else:
            rol = Rol.agente
            with session.begin_nested() as efectos:
                salida, acciones, denegaciones = _conversar(session, deudor, llm if llm is not None else obtener_llm())
                tipos = {accion.tipo for accion in acciones}
                derivacion = "derivacion" in tipos
                if "bloqueo_guardrail" in tipos or (derivacion and tipos & {"link_pago", "promesa"}):
                    # Los pagos deben quedar confirmados en el texto visible del turno.
                    efectos.rollback()
                    acciones = [accion for accion in acciones if accion.tipo not in {"link_pago", "promesa"}]
            if derivacion:
                deudor.derivada = True
        respuesta = Mensaje(
            deudor_id=deudor_id, rol=rol, texto=salida, acciones=[asdict(accion) for accion in acciones],
        )
        session.add(respuesta)
        derivado = deudor.derivada
        session.commit()
    except Exception:
        session.rollback()
        raise

    if respuesta.creado_en.tzinfo is None:
        set_committed_value(respuesta, "creado_en", respuesta.creado_en.replace(tzinfo=timezone.utc))
    return ResultadoTurno(respuesta, acciones, derivado, denegaciones)
