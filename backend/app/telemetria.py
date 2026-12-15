import logging
import os
from contextlib import contextmanager, nullcontext


logger = logging.getLogger(__name__)


@contextmanager
def telemetria(servicio: str):
    if not os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "").strip():
        yield None
        return
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        logger.warning("Se configuró OTLP pero faltan las dependencias de trazas.")
        yield None
        return

    # Un recurso explícito evita adjuntar detalles del host y del proceso.
    proveedor = TracerProvider(resource=Resource({"service.name": servicio}))
    proveedor.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(timeout=3)))
    try:
        yield proveedor.get_tracer("app.cobranza")
    finally:
        proveedor.shutdown()


def traza(trazador, nombre, **kwargs):
    if trazador is None:
        return nullcontext()
    # SQL y proveedores pueden incluir datos sensibles en excepciones.
    return trazador.start_as_current_span(nombre, record_exception=False, set_status_on_exception=False, **kwargs)


async def instrumentar_http(request, call_next):
    trazador = getattr(request.app.state, "trazador", None)
    if trazador is None:
        return await call_next(request)

    from opentelemetry.trace import SpanKind, Status, StatusCode

    metodo = request.method if request.method in {"GET", "POST", "OPTIONS", "HEAD"} else "OTHER"
    estado = 500
    with traza(trazador, "HTTP", kind=SpanKind.SERVER) as span:
        try:
            respuesta = await call_next(request)
            estado = respuesta.status_code
            return respuesta
        finally:
            ruta = getattr(request.scope.get("route"), "path_format", None)
            if ruta:
                span.update_name(f"{metodo} {ruta}")
                span.set_attribute("http.route", ruta)
            span.set_attribute("http.request.method", metodo)
            span.set_attribute("http.response.status_code", estado)
            if estado >= 500:
                span.set_status(Status(StatusCode.ERROR))
