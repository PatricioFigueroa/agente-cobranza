from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.agent.tools import ESQUEMAS, ErrorHerramienta, Herramientas, hoy_chile
from app.models import Deuda, Deudor, EstadoDeuda, EstadoPromesa, LinkPago, Promesa
from apoyo_agente import sesion_agente


def test_esquemas_estrictos_y_consulta_acotada(sesion_agente):
    for esquema in ESQUEMAS:
        entrada = esquema["input_schema"]
        assert esquema["strict"] is True
        assert entrada["additionalProperties"] is False
        assert set(entrada["required"]) == entrada["properties"].keys()
        assert "deudor_id" not in entrada["properties"]
    herramientas = Herramientas(sesion_agente, sesion_agente.get(Deudor, 1))
    deudas = herramientas.ejecutar("consultar_deudas", {})["deudas"]
    assert [deuda["deuda_id"] for deuda in deudas] == [1]
    assert deudas[0]["saldo"] == 12345
    assert deudas[0]["dias_mora"] == max(0, (hoy_chile() - date(2026, 1, 1)).days)


@pytest.mark.parametrize(("nombre", "argumentos"), [
    ("consultar_deudas", {"deudor_id": 2}),
    ("generar_link_pago", {"deuda_id": 2, "monto": 1000}),
    ("registrar_promesa", {"deuda_id": 2, "monto": 1000, "fecha": "2099-01-01"}),
    ("generar_link_pago", {"deuda_id": True, "monto": 1000}),
    ("generar_link_pago", {"deuda_id": 1, "monto": 1000.0}),
])
def test_rechaza_argumentos_ajenos_o_invalidos(sesion_agente, nombre, argumentos):
    herramientas = Herramientas(sesion_agente, sesion_agente.get(Deudor, 1))
    with pytest.raises(ErrorHerramienta):
        herramientas.ejecutar(nombre, argumentos)
    assert sesion_agente.scalars(select(LinkPago)).all() == []
    assert sesion_agente.scalars(select(Promesa)).all() == []


@pytest.mark.parametrize("estado", [EstadoDeuda.en_juicio, EstadoDeuda.concursal, EstadoDeuda.pagada])
def test_link_rechaza_estados_no_pagables(sesion_agente, estado):
    sesion_agente.get(Deuda, 1).estado = estado
    herramientas = Herramientas(sesion_agente, sesion_agente.get(Deudor, 1))
    with pytest.raises(ErrorHerramienta):
        herramientas.generar_link_pago(1, 1000)


def test_link_por_saldo_menor_que_cuota(sesion_agente):
    sesion_agente.get(Deuda, 1).saldo = 800
    herramientas = Herramientas(sesion_agente, sesion_agente.get(Deudor, 1))
    for monto in (0, 799, 801, 1000):
        with pytest.raises(ErrorHerramienta):
            herramientas.generar_link_pago(1, monto)
    resultado = herramientas.generar_link_pago(1, 800)
    link = sesion_agente.scalar(select(LinkPago))
    assert resultado == {"deuda_id": 1, "acreedor": "Acreedor 1", "producto": "Crédito", "monto": 800, "url": link.url}
    assert link.url.startswith("https://pagos.demo/")
    assert len(link.token) == 11


def test_promesa_valida_rango_y_reemplaza_solo_una_promesa_vigente(sesion_agente):
    herramientas = Herramientas(sesion_agente, sesion_agente.get(Deudor, 1))
    hoy = hoy_chile()
    manana = (hoy + timedelta(days=1)).isoformat()
    for fecha in (hoy.isoformat(), (hoy + timedelta(days=31)).isoformat(), "2026-02-30", "20261215"):
        with pytest.raises(ErrorHerramienta):
            herramientas.registrar_promesa(1, 1000, fecha)
    for monto in (999, 12346):
        with pytest.raises(ErrorHerramienta):
            herramientas.registrar_promesa(1, monto, manana)
    herramientas.registrar_promesa(1, 1000, manana)
    herramientas.registrar_promesa(1, 12345, (hoy + timedelta(days=30)).isoformat())
    promesas = sesion_agente.scalars(select(Promesa).order_by(Promesa.id)).all()
    assert [p.estado for p in promesas] == [EstadoPromesa.reemplazada, EstadoPromesa.vigente]


@pytest.mark.parametrize("estado", [EstadoDeuda.en_juicio, EstadoDeuda.concursal, EstadoDeuda.pagada])
def test_promesa_rechaza_deudas_que_no_se_gestionan(sesion_agente, estado):
    sesion_agente.get(Deuda, 1).estado = estado
    herramientas = Herramientas(sesion_agente, sesion_agente.get(Deudor, 1))
    with pytest.raises(ErrorHerramienta, match="no admite compromisos"):
        herramientas.registrar_promesa(1, 1000, (herramientas.hoy + timedelta(days=1)).isoformat())
    assert sesion_agente.scalars(select(Promesa)).all() == []


def test_saldo_cero_no_admite_link_ni_promesa_por_cero(sesion_agente):
    deuda = sesion_agente.get(Deuda, 1)
    deuda.saldo = deuda.cuota_minima = 0
    herramientas = Herramientas(sesion_agente, sesion_agente.get(Deudor, 1))
    with pytest.raises(ErrorHerramienta):
        herramientas.generar_link_pago(1, 0)
    with pytest.raises(ErrorHerramienta):
        herramientas.registrar_promesa(1, 0, (herramientas.hoy + timedelta(days=1)).isoformat())


def test_promesa_por_saldo_menor_que_cuota(sesion_agente):
    sesion_agente.get(Deuda, 1).saldo = 800
    herramientas = Herramientas(sesion_agente, sesion_agente.get(Deudor, 1))
    manana = (herramientas.hoy + timedelta(days=1)).isoformat()
    for monto in (799, 801):
        with pytest.raises(ErrorHerramienta):
            herramientas.registrar_promesa(1, monto, manana)

    assert herramientas.registrar_promesa(1, 800, manana) == {
        "deuda_id": 1, "acreedor": "Acreedor 1", "producto": "Crédito", "monto": 800, "fecha_compromiso": manana,
    }
    assert sesion_agente.scalar(select(Promesa)).monto == 800
