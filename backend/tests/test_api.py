from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import api
from app.db import DATABASE_URL
from app.models import Canal, Deuda, Deudor, EstadoDeuda, Gestion, LinkPago, Mensaje, Promesa, Rol


AHORA = datetime(2025, 7, 7, 16, tzinfo=timezone.utc)


@pytest.fixture
def reloj(monkeypatch):
    from app import api

    monkeypatch.setattr(api, "ahora_utc", lambda: AHORA)


@pytest.fixture
def deudor(session):
    deudor = Deudor(nombre="Ana Demo", rut="12345678-5", telefono="+56912345678", email="ana@example.test")
    deudor.deudas.append(
        Deuda(acreedor="Crédito Demo", producto="Consumo", monto_original=100_000,
              saldo=70_000, cuota_minima=10_000, vencimiento=date(2025, 6, 27), estado=EstadoDeuda.morosa)
    )
    session.add(deudor)
    session.commit()
    return deudor


@pytest.fixture
def agente_simulado(monkeypatch):
    def responder(session, deudor_id, texto):
        deudor = session.get(Deudor, deudor_id)
        if deudor is None:
            raise LookupError(deudor_id)
        if deudor.derivada:
            rol, mensaje = Rol.sistema, "Un ejecutivo continuará esta conversación."
            acciones = []
        else:
            rol, mensaje = Rol.agente, "Revisé tu cuenta."
            acciones = [SimpleNamespace(tipo="consulta", detalle="Consulta de deudas")]
        respuesta = Mensaje(deudor_id=deudor_id, rol=rol, texto=mensaje, creado_en=AHORA,
                            acciones=[vars(accion) for accion in acciones])
        session.add_all([Mensaje(deudor_id=deudor_id, rol=Rol.deudor, texto=texto, creado_en=AHORA), respuesta])
        session.commit()
        return SimpleNamespace(respuesta=respuesta, acciones=acciones, derivado=deudor.derivada)

    monkeypatch.setattr(api, "responder", responder)


@pytest.mark.parametrize(("key", "modo"), [(None, "guionado"), ("", "guionado"), ("demo", "claude")])
def test_health(client, monkeypatch, key, modo):
    if key is None:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    else:
        monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    assert client.get("/api/health").json() == {"ok": True, "llm": modo}


def test_cors_para_el_frontend_de_desarrollo(client):
    respuesta = client.options("/api/deudores/1/conversacion", headers={
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "Content-Type",
    })
    assert respuesta.status_code == 200
    assert respuesta.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_lista_filtra_por_el_estado_mas_grave(client, session, deudor, reloj):
    deudor.deudas.append(
        Deuda(acreedor="Crédito Demo", producto="Tarjeta", monto_original=40_000,
              saldo=30_000, cuota_minima=5_000, vencimiento=date(2025, 7, 1), estado=EstadoDeuda.concursal)
    )
    session.commit()

    assert client.get("/api/deudores?estado=morosa").json() == []
    assert client.get("/api/deudores?estado=concursal").json() == [
        {"id": deudor.id, "nombre": "Ana Demo", "rut": "12.345.***-*", "saldo_total": 100_000,
         "dias_mora_max": 10, "estado": "concursal"},
    ]


def test_detalle_muestra_solo_los_campos_publicos(client, session, deudor, reloj):
    deuda = deudor.deudas[0]
    session.add_all([
        Gestion(deudor_id=deudor.id, canal=Canal.email, creada_en=AHORA),
        Promesa(deuda_id=deuda.id, monto=10_000, fecha_compromiso=date(2025, 7, 9)),
        LinkPago(deuda_id=deuda.id, monto=10_000, token="token-demo", creado_en=AHORA),
    ])
    session.commit()

    respuesta = client.get(f"/api/deudores/{deudor.id}")
    assert respuesta.status_code == 200
    detalle = respuesta.json()
    assert detalle["telefono"].endswith("5678")
    assert deudor.telefono not in respuesta.text
    assert deudor.rut not in respuesta.text
    assert set(detalle) == {"id", "nombre", "rut", "saldo_total", "dias_mora_max", "estado", "telefono",
                            "derivada", "deudas", "gestiones", "promesas", "links"}
    assert detalle["deudas"] == [
        {"id": deuda.id, "acreedor": "Crédito Demo", "producto": "Consumo", "monto_original": 100_000,
         "saldo": 70_000, "cuota_minima": 10_000, "vencimiento": "2025-06-27", "dias_mora": 10, "estado": "morosa"},
    ]
    assert detalle["gestiones"] == [{"id": 1, "canal": "email", "creada_en": "2025-07-07T16:00:00Z", "resultado": "registrada"}]
    assert detalle["promesas"] == [{"id": 1, "deuda_id": deuda.id, "monto": 10_000,
                                    "fecha_compromiso": "2025-07-09", "estado": "vigente"}]
    assert detalle["links"] == [{"id": 1, "deuda_id": deuda.id, "monto": 10_000,
                                 "url": "https://pagos.demo/token-demo", "creado_en": "2025-07-07T16:00:00Z"}]


@pytest.mark.parametrize(
    ("metodo", "ruta", "body"),
    [("GET", "", {}), ("GET", "/conversacion", {}),
     ("POST", "/gestiones", {"json": {"canal": "email"}}),
     ("POST", "/conversacion", {"json": {"texto": "Hola"}})],
)
def test_deudor_inexistente(client, agente_simulado, metodo, ruta, body):
    assert client.request(metodo, f"/api/deudores/999{ruta}", **body).status_code == 404


def test_gestion_permitida_se_guarda_y_bloquea_la_siguiente(client, session, deudor, reloj):
    ruta = f"/api/deudores/{deudor.id}/gestiones"
    creada = client.post(ruta, json={"canal": "llamada"})
    assert creada.status_code == 201
    assert creada.json() == {"id": 1, "canal": "llamada", "creada_en": "2025-07-07T16:00:00Z", "resultado": "registrada"}
    bloqueada = client.post(ruta, json={"canal": "visita"})
    assert bloqueada.status_code == 409
    detalle = bloqueada.json()["detail"]
    assert detalle["codigo"] == "limite_llamadas_visitas"
    assert detalle["motivo"]
    assert session.scalar(select(func.count()).select_from(Gestion)) == 1


def test_canal_invalido(client, deudor):
    assert client.post(f"/api/deudores/{deudor.id}/gestiones", json={"canal": "fax"}).status_code == 422


@pytest.mark.parametrize("texto", ["  \t ", "a" * 1001])
def test_texto_invalido(client, deudor, agente_simulado, texto):
    assert client.post(f"/api/deudores/{deudor.id}/conversacion", json={"texto": texto}).status_code == 422


@pytest.mark.parametrize("largo", [1, 1000])
def test_conversacion_guarda_texto_recortado_y_ordena_historial(client, session, deudor, agente_simulado, largo):
    session.add(Mensaje(deudor_id=deudor.id, rol=Rol.sistema, texto="Antes", creado_en=AHORA - timedelta(days=1)))
    session.commit()
    ruta = f"/api/deudores/{deudor.id}/conversacion"
    texto = "a" * largo
    respuesta = client.post(ruta, json={"texto": f" \t{texto} \n"})
    assert respuesta.status_code == 200
    turno = respuesta.json()
    assert turno["derivado"] is False
    assert turno["acciones"] == [{"tipo": "consulta", "detalle": "Consulta de deudas"}]
    historial = client.get(ruta).json()
    assert [(mensaje["rol"], mensaje["texto"]) for mensaje in historial] == [
        ("sistema", "Antes"), ("deudor", texto), ("agente", "Revisé tu cuenta."),
    ]
    assert turno["respuesta"] == historial[-1]
    assert historial[-1]["acciones"] == turno["acciones"]
    assert historial[0]["acciones"] == []


def test_detalle_refleja_la_derivacion_guardada(client, deudor, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    ruta = f"/api/deudores/{deudor.id}"
    assert client.get(ruta).json()["derivada"] is False

    turno = client.post(f"{ruta}/conversacion", json={"texto": "Quiero hablar con un ejecutivo"}).json()
    assert turno["respuesta"]["rol"] == "agente"
    assert turno["derivado"] is True
    assert client.get(ruta).json()["derivada"] is True


def test_conversacion_derivada_devuelve_el_mensaje_del_sistema(client, session, deudor, agente_simulado):
    deudor.derivada = True
    session.commit()
    respuesta = client.post(f"/api/deudores/{deudor.id}/conversacion", json={"texto": "Hola"})
    assert respuesta.status_code == 200
    turno = respuesta.json()
    assert turno["derivado"] is True
    assert turno["respuesta"]["rol"] == "sistema"
    assert turno["respuesta"]["texto"] == "Un ejecutivo continuará esta conversación."


@pytest.mark.postgres
@pytest.mark.skipif(not DATABASE_URL.startswith("postgresql"), reason="Se requiere PostgreSQL para esta prueba.")
def test_api_lee_la_base_postgres_migrada_y_sembrada():
    from app.main import app

    with TestClient(app) as client:
        respuesta = client.get("/api/deudores?estado=concursal")
        assert respuesta.status_code == 200
        assert len(respuesta.json()) == 1
        detalle = client.get(f"/api/deudores/{respuesta.json()[0]['id']}").json()
        assert detalle["deudas"][0]["estado"] == "concursal"
        assert detalle["rut"].endswith(".***-*")


@pytest.mark.postgres
@pytest.mark.skipif(not DATABASE_URL.startswith("postgresql"), reason="Se requiere PostgreSQL para esta prueba.")
def test_turno_guionado_escribe_link_y_acciones_en_postgres(monkeypatch):
    from app.main import app

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with TestClient(app) as client:
        detalles = [client.get(f"/api/deudores/{d['id']}").json() for d in client.get("/api/deudores?estado=morosa").json()]
        deudor = next(d for d in detalles if len(d["deudas"]) == 1 and not d["derivada"])
        ruta = f"/api/deudores/{deudor['id']}"
        turno = client.post(f"{ruta}/conversacion", json={"texto": "Quiero pagar la cuota mínima."}).json()
        assert [accion["tipo"] for accion in turno["acciones"]] == ["consulta", "link_pago"]
        assert client.get(f"{ruta}/conversacion").json()[-1]["acciones"] == turno["acciones"]
        links = client.get(ruta).json()["links"]
        assert [link["monto"] for link in links] == [min(deudor["deudas"][0]["cuota_minima"], deudor["deudas"][0]["saldo"])]
