import logging
from time import sleep
from uuid import UUID, uuid4

from sqlalchemy.exc import SQLAlchemyError

from .cartera import contar_cartera
from .config import redis_url
from .db import SessionLocal
from .informes import ColaNoDisponible, cola_informes, confirmar, consultar, inicializar_grupo, recibir
from .schemas import InformeCartera
from .telemetria import telemetria, traza


logger = logging.getLogger(__name__)


def procesar(conexion, entrega, trazador=None) -> None:
    mensaje_id, datos = entrega
    informe_id = UUID(datos["id"])
    with traza(trazador, "cartera.generar_informe") as span:
        informe = consultar(conexion, informe_id)
        if informe and informe.estado == "pendiente":
            try:
                with SessionLocal() as session:
                    resumen = contar_cartera(session)
                informe = InformeCartera(id=informe_id, estado="completado", resumen=resumen)
            except SQLAlchemyError:
                logger.error("No se pudo consultar la cartera para generar un informe.")
                informe = InformeCartera(id=informe_id, estado="fallido")
        confirmar(conexion, mensaje_id, informe or InformeCartera(id=informe_id, estado="fallido"))
        if span is not None:
            span.set_attribute("cobranza.informe.estado", informe.estado if informe else "vencido")


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    if not redis_url():
        raise SystemExit("Configura COBRANZA_REDIS_URL para iniciar el trabajador.")
    nombre = f"trabajador-{uuid4()}"
    with telemetria("agente-cobranza-worker") as trazador:
        while True:
            try:
                with cola_informes() as conexion:
                    inicializar_grupo(conexion)
                    while True:
                        entrega = recibir(conexion, nombre)
                        if entrega:
                            procesar(conexion, entrega, trazador)
            except ColaNoDisponible:
                logger.warning("La cola de informes no está disponible. Se reintentará.")
                sleep(2)


if __name__ == "__main__":
    main()
