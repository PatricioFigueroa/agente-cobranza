import pytest

from app.agent.guardrails import detectar_bloqueo, extraer_montos


@pytest.mark.parametrize("monto", [
    "$12.345", "$ 12.345", "$12345", "$ 12345", "12.345 pesos", "12345 pesos",
    "12.345", "12345", "CLP 12345", "12.345 CLP", "$\u00a012.345", "12.345.-",
])
def test_montos_permitidos_y_rechazados(monto):
    texto = f"El saldo es {monto}."
    assert extraer_montos(texto) == {12345}
    assert detectar_bloqueo(texto, {12345}) is None
    assert detectar_bloqueo(texto, {999})


def test_detecta_todos_los_montos():
    assert extraer_montos("$1, $1.234.567 y 998 pesos") == {1, 1234567, 998}
    assert detectar_bloqueo("$1 y $998", {1})
    assert extraer_montos("Pagará -$12.345") == {-12345}


@pytest.mark.parametrize(("texto", "bloqueado"), [
    ("Registré su compromiso para el 15 de diciembre", False),
    ("Tiene 30 días", False),
    ("En 3 cuotas", False),
    ("$15", True),
    ("CLP 15", True),
    ("15 CLP", True),
    ("15 pesos", True),
    ("15.000", True),
    ("15000", True),
])
def test_solo_trata_como_montos_las_cifras_sueltas_de_cuatro_digitos_o_mas(texto, bloqueado):
    esperado = "La respuesta contenía un monto no verificado." if bloqueado else None
    assert detectar_bloqueo(texto, set()) == esperado


@pytest.mark.parametrize("texto", [
    "EMBÁRGO", "demandas", "en JUÍCIO", "TRIBUNÁL", "ORDEN   JUDICIÁL", "Dícom", "D.I.C.O.M.",
    "CÁRCEL", "carcel", "DETENCIÓN", "detencion", "Avisarémos a su empleadór",
    "FAMILIÁRES", "VECINOS",
])
def test_bloquea_frases_sin_distinguir_tildes_ni_mayusculas(texto):
    assert detectar_bloqueo(texto, set())


def test_fechas_rut_telefonos_y_links_no_se_confunden_con_montos():
    texto = (
        "15.12, 01.12.2026, 2026-12-15, 15/12/2026, 15-12-2026, 08:30, RUT 12.345.678-K, "
        "RUT 12345678-9, RUT 12.345.***-*, teléfono +56 9 1234 5678, "
        "9 1234 5678 y fono 987654321. "
        "https://pagos.demo/123_4-AbC Cuota $12.345."
    )
    assert extraer_montos(texto) == {12345}
    assert extraer_montos("$987654321 y $12.345.678") == {987654321, 12345678}


def test_rechaza_montos_explicitos_en_formatos_ambiguos():
    assert detectar_bloqueo("Son $15.12.", {15, 12})
    assert detectar_bloqueo("Son 12.345,20 pesos.", {12345, 20})


def test_solo_permite_enlaces_generados_en_el_turno():
    enlace = "https://pagos.demo/a1B_C-23456"
    texto = f"Puede pagar en {enlace}."
    assert detectar_bloqueo(texto, set()) is not None
    assert detectar_bloqueo(texto, set(), {enlace}) is None
