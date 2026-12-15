import os
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import api, informes, worker
from app.db import DATABASE_URL
from app.main import app
from app.models import Canal, Deuda, Deudor, EstadoDeuda, EstadoPromesa, Gestion, Promesa


OPERADOR = {"Authorization": "Bearer " + "A" * 43}
LECTURA = {"Authorization": "Bearer " + "B" * 43}


@pytest.fixture
def configurar_roles(monkeypatch):
    monkeypatch.setenv("COBRANZA_AUTH_REQUIRED", "1")
    monkeypatch.setenv("COBRANZA_TOKEN_OPERADOR", "A" * 43)
    monkeypatch.setenv("COBRANZA_TOKEN_LECTURA", "B" * 43)


def test_roles_en_lecturas_y_escrituras(client, configurar_roles, monkeypatch):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/sesion", headers=OPERADOR).json() == {
        "rol": "operador", "autenticacion_requerida": True,
    }
    assert client.get("/api/sesion", headers=LECTURA).json() == {
        "rol": "lectura", "autenticacion_requerida": True,
    }
    para_lector = client.get("/api/deudores", headers=LECTURA)
    assert para_lector.status_code == 200
    assert para_lector.headers["cache-control"] == "no-store"
    for headers in [{}, {"Authorization": "Bearer incorrecto"}, {"Authorization": "Basic abc"}]:
        protegida = client.get("/api/cartera/resumen", headers=headers)
        assert protegida.status_code == 401
        assert protegida.headers["www-authenticate"] == "Bearer"

    rutas_escritura = [
        ("/api/deudores/1/conversacion", {"texto": "Hola"}),
        ("/api/deudores/1/gestiones", {"canal": "email"}),
        ("/api/cartera/informes", None),
    ]
    for ruta, datos in rutas_escritura:
        assert client.post(ruta, headers=LECTURA, json=datos).status_code == 403
    monkeypatch.delenv("COBRANZA_REDIS_URL", raising=False)
    assert client.post("/api/cartera/informes", headers=OPERADOR).status_code == 503
    assert client.post("/api/deudores/1/gestiones", headers=OPERADOR, json={"canal": "email"}).status_code == 404


@pytest.mark.parametrize("lectura", ["", "B" * 31, "A" * 43, "#" * 43])
def test_configuracion_invalida_rechaza_acceso(client, configurar_roles, monkeypatch, lectura):
    monkeypatch.setenv("COBRANZA_TOKEN_LECTURA", lectura)
    monkeypatch.setenv("COBRANZA_AUTH_REQUIRED", "0")
    assert client.get("/api/deudores", headers=OPERADOR).status_code == 503


def test_modo_demo_y_acceso_obligatorio_sin_tokens(client, monkeypatch):
    monkeypatch.delenv("COBRANZA_AUTH_REQUIRED", raising=False)
    monkeypatch.delenv("COBRANZA_TOKEN_OPERADOR", raising=False)
    monkeypatch.delenv("COBRANZA_TOKEN_LECTURA", raising=False)
    assert client.get("/api/sesion").json() == {"rol": "operador", "autenticacion_requerida": False}
    monkeypatch.setenv("COBRANZA_AUTH_REQUIRED", "1")
    assert client.get("/api/deudores").status_code == 503


def test_cors_admite_credencial(client):
    respuesta = client.options("/api/cartera/resumen", headers={
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "Authorization",
    })
    assert respuesta.status_code == 200
    assert "authorization" in respuesta.headers["access-control-allow-headers"].lower()


def test_resumen_usa_estado_mas_grave_y_total_de_cada_deuda(client, session, monkeypatch):
    monkeypatch.delenv("COBRANZA_REDIS_URL", raising=False)
    vacio = client.get("/api/cartera/resumen").json()
    assert vacio == {
        "total_deudores": 0, "saldo_total": 0, "derivadas": 0, "promesas_vigentes": 0, "gestiones": 0,
        "deudores_por_estado": {estado.value: 0 for estado in EstadoDeuda}, "informes_disponibles": False,
    }

    demo = Deudor(nombre="Ana", rut="12345678-5", telefono="12345678", email="ana@example.test", derivada=True)
    sin_deudas = Deudor(nombre="Juan", rut="12345678-6", telefono="23456789", email="juan@example.test")
    for estado, saldo in [(EstadoDeuda.morosa, 70_000), (EstadoDeuda.concursal, 30_000)]:
        demo.deudas.append(Deuda(
            acreedor="Demo", producto="Consumo", monto_original=100_000, saldo=saldo,
            cuota_minima=10_000, vencimiento=date(2025, 6, 27), estado=estado,
        ))
    session.add_all([demo, sin_deudas])
    session.flush()
    for estado in (EstadoPromesa.vigente, EstadoPromesa.reemplazada):
        session.add(Promesa(deuda_id=demo.deudas[0].id, monto=10_000, fecha_compromiso=date(2025, 7, 2), estado=estado))
    session.add(Gestion(deudor_id=demo.id, canal=Canal.email))
    session.commit()

    assert client.get("/api/cartera/resumen").json() == {
        "total_deudores": 2, "saldo_total": 100_000, "derivadas": 1, "promesas_vigentes": 1, "gestiones": 1,
        "deudores_por_estado": {"al_dia": 0, "morosa": 0, "en_juicio": 0, "concursal": 1, "pagada": 1},
        "informes_disponibles": False,
    }


@pytest.mark.postgres
@pytest.mark.skipif(not DATABASE_URL.startswith("postgresql"), reason="PostgreSQL requerido")
def test_resumen_agrupa_la_cartera_postgres():
    with TestClient(app) as client:
        cartera = client.get("/api/deudores").json()
        resumen = client.get("/api/cartera/resumen").json()
        assert cartera
        assert resumen["total_deudores"] == len(cartera)
        assert resumen["saldo_total"] == sum(deudor["saldo_total"] for deudor in cartera)
        assert resumen["deudores_por_estado"] == {
            estado.value: sum(deudor["estado"] == estado for deudor in cartera)
            for estado in EstadoDeuda
        }


@pytest.fixture
def redis_pruebas(monkeypatch):
    url = os.getenv("COBRANZA_TEST_REDIS_URL")
    if not url:
        pytest.skip("Redis de prueba requerido")
    monkeypatch.setenv("COBRANZA_REDIS_URL", url)
    flujo = f"prueba:cobranza:{uuid4()}"
    monkeypatch.setattr(informes, "FLUJO", flujo)
    with informes.cola_informes() as conexion:
        try:
            yield conexion
        finally:
            claves = list(conexion.scan_iter(match=f"{flujo}*"))
            if claves:
                conexion.delete(*claves)


def test_informe_redis_recupera_trabajo_y_conserva_el_primer_resultado(client, redis_pruebas, engine, monkeypatch):
    from sqlalchemy.orm import sessionmaker

    monkeypatch.setattr(worker, "SessionLocal", sessionmaker(bind=engine))
    conexion = redis_pruebas
    assert client.get("/api/cartera/resumen").json()["informes_disponibles"] is True
    solicitado = client.post("/api/cartera/informes")
    assert solicitado.status_code == 202
    pendiente = solicitado.json()
    assert pendiente == {"id": pendiente["id"], "estado": "pendiente", "resumen": None}
    ruta = f"/api/cartera/informes/{pendiente['id']}"
    assert client.get(ruta).json() == pendiente

    informes.inicializar_grupo(conexion)
    enviado = informes.recibir(conexion, "trabajador_interrumpido")
    assert enviado[1] == {"id": pendiente["id"]}
    assert conexion.xpending(informes.FLUJO, informes.GRUPO)["pending"] == 1
    monkeypatch.setattr(informes, "REINTENTAR_TRAS_MS", 0)
    recuperado = informes.recibir(conexion, "trabajador_actual")
    assert recuperado == enviado

    worker.procesar(conexion, recuperado)
    terminado = client.get(ruta).json()
    assert terminado["estado"] == "completado"
    assert terminado["resumen"]["total_deudores"] == 0
    assert "informes_disponibles" not in terminado["resumen"]
    clave = f"{informes.FLUJO}:{pendiente['id']}"
    assert 0 < conexion.ttl(clave) <= informes.VIGENCIA
    assert conexion.xlen(informes.FLUJO) == 0

    worker.procesar(conexion, enviado)
    assert client.get(ruta).json() == terminado
    conexion.delete(clave)
    assert client.get(ruta).status_code == 404


def test_trazas_otlp_excluyen_texto_token_e_identificadores(configurar_roles, monkeypatch):
    modulo = pytest.importorskip("opentelemetry.proto.collector.trace.v1.trace_service_pb2")
    pytest.importorskip("opentelemetry.exporter.otlp.proto.http.trace_exporter")
    solicitudes = []

    class Receptor(BaseHTTPRequestHandler):
        def do_POST(self):
            solicitudes.append(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    def responder(*_):
        return SimpleNamespace(
            respuesta=SimpleNamespace(
                id=7213, rol="agente", texto="Una respuesta privada",
                acciones=[], creado_en=datetime(2025, 7, 3, tzinfo=timezone.utc),
            ),
            acciones=[], derivado=False,
        )

    receptor = HTTPServer(("127.0.0.1", 0), Receptor)
    hilo = Thread(target=receptor.serve_forever, daemon=True)
    hilo.start()
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", f"http://127.0.0.1:{receptor.server_port}/v1/traces")
    monkeypatch.setenv("OTEL_TRACES_SAMPLER", "always_on")
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_HEADERS", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_HEADERS", raising=False)
    monkeypatch.setattr(api, "responder", responder)
    try:
        with TestClient(app) as client:
            respuesta = client.post(
                "/api/deudores/67559/conversacion?busqueda=texto-privado", headers=OPERADOR,
                json={"texto": "Un mensaje privado con RUT 12345678-5"},
            )
            assert respuesta.status_code == 200
            assert client.get("/api/desconocido/identificador-privado").status_code == 404
    finally:
        receptor.shutdown()
        hilo.join()
        receptor.server_close()

    assert solicitudes, "El receptor local no recibió trazas OTLP."
    spans = {}
    for datos in solicitudes:
        exportacion = modulo.ExportTraceServiceRequest.FromString(datos)
        contenido = str(exportacion)
        for valor in (
            "67559", "7213", "12345678-5", "mensaje privado", "respuesta privada",
            "texto-privado", "identificador-privado", OPERADOR["Authorization"],
        ):
            assert valor not in contenido
        for recurso in exportacion.resource_spans:
            for ambito in recurso.scope_spans:
                spans.update({span.name: span for span in ambito.spans})
    padre = spans["POST /api/deudores/{deudor_id}/conversacion"]
    turno = spans["cobranza.turno"]
    assert turno.parent_span_id == padre.span_id
    assert padre.end_time_unix_nano > padre.start_time_unix_nano
    assert turno.end_time_unix_nano > turno.start_time_unix_nano
    atributos_http = {atributo.key: atributo.value for atributo in padre.attributes}
    assert atributos_http["http.route"].string_value == "/api/deudores/{deudor_id}/conversacion"
    assert atributos_http["http.response.status_code"].int_value == 200
    desconocido = {atributo.key: atributo.value for atributo in spans["HTTP"].attributes}
    assert "http.route" not in desconocido
    assert desconocido["http.response.status_code"].int_value == 404
    atributos = {atributo.key: atributo.value for atributo in turno.attributes}
    assert atributos["cobranza.turno.acciones"].int_value == 0
    assert not atributos["cobranza.turno.derivado"].bool_value
