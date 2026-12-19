from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.compliance import Decision, Politica, evaluar_gestion
from app.models import Canal, EstadoDeuda, Gestion


SANTIAGO = ZoneInfo("America/Santiago")
AHORA = datetime(2025, 7, 7, 16, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("dia", "hora", "minuto", "codigo"),
    [
        (7, 7, 59, "horario_inhabil"),
        (7, 8, 0, None),
        (7, 19, 59, None),
        (7, 20, 0, "horario_inhabil"),
        (5, 12, 0, None),
        (6, 12, 0, "horario_inhabil"),
    ],
)
def test_horario_de_santiago(dia, hora, minuto, codigo):
    ahora = datetime(2025, 7, dia, hora, minuto, tzinfo=SANTIAGO)
    decision = evaluar_gestion(Canal.llamada, ahora, [], EstadoDeuda.morosa)
    assert decision.codigo == codigo
    assert decision.permitida is (codigo is None)
    assert bool(decision.motivo) is (codigo is not None)


def test_feriado_bloquea_la_gestion():
    navidad = datetime(2026, 12, 25, 10, tzinfo=SANTIAGO)
    viernes_habil = datetime(2026, 12, 18, 10, tzinfo=SANTIAGO)
    assert evaluar_gestion(Canal.llamada, navidad, [], EstadoDeuda.morosa).codigo == "horario_inhabil"
    assert evaluar_gestion(Canal.llamada, viernes_habil, [], EstadoDeuda.morosa).permitida


def test_politica_permite_configurar_dias_habiles():
    sabado = datetime(2025, 7, 5, 12, tzinfo=SANTIAGO)
    politica = Politica(dias_habiles=frozenset(range(5)))
    decision = evaluar_gestion(Canal.llamada, sabado, [], EstadoDeuda.morosa, politica)
    assert decision.codigo == "horario_inhabil"


@pytest.mark.parametrize(
    ("abril", "permitida"), [(5, False), (12, True)]
)
def test_horario_considera_el_cambio_de_hora_en_chile(abril, permitida):
    ahora = datetime(2025, 4, abril, 23, 30, tzinfo=timezone.utc)
    assert evaluar_gestion(Canal.llamada, ahora, [], EstadoDeuda.morosa).permitida is permitida


@pytest.mark.parametrize(
    ("antiguedad", "codigo"),
    [(timedelta(days=7) - timedelta(microseconds=1), "limite_llamadas_visitas"),
     (timedelta(days=7), None)],
)
def test_llamada_y_visita_comparten_ventana_de_siete_dias(antiguedad, codigo):
    previas = [Gestion(canal=Canal.llamada, creada_en=AHORA - antiguedad)]
    assert evaluar_gestion(Canal.visita, AHORA, previas, EstadoDeuda.morosa).codigo == codigo


@pytest.mark.parametrize(
    ("antiguedad", "codigo"),
    [(timedelta(days=7) - timedelta(microseconds=1), "limite_mensajes"),
     (timedelta(days=7), None)],
)
def test_sms_email_y_whatsapp_comparten_ventana_de_siete_dias(antiguedad, codigo):
    previas = [
        Gestion(canal=Canal.email, creada_en=AHORA - timedelta(days=3)),
        Gestion(canal=Canal.sms, creada_en=AHORA - antiguedad),
        Gestion(canal=Canal.llamada, creada_en=AHORA - timedelta(hours=1)),
    ]
    assert evaluar_gestion(Canal.whatsapp, AHORA, previas, EstadoDeuda.morosa).codigo == codigo


@pytest.mark.parametrize(
    ("antiguedad", "codigo"),
    [(timedelta(hours=48) - timedelta(microseconds=1), "separacion_minima"),
     (timedelta(hours=48), None)],
)
def test_separacion_de_48_horas_con_fecha_sin_zona_de_sqlite(antiguedad, codigo):
    previa = Gestion(canal=Canal.sms, creada_en=(AHORA - antiguedad).replace(tzinfo=None))
    assert evaluar_gestion(Canal.email, AHORA, [previa], EstadoDeuda.morosa).codigo == codigo


def test_separacion_mide_horas_transcurridas_en_el_cambio_de_hora():
    ahora = datetime(2025, 4, 7, 10, tzinfo=SANTIAGO)
    previa = Gestion(canal=Canal.sms, creada_en=datetime(2025, 4, 5, 10, 30, tzinfo=SANTIAGO))
    assert evaluar_gestion(Canal.email, ahora, [previa], EstadoDeuda.morosa) == Decision(True, None, None)


@pytest.mark.parametrize("estado", [EstadoDeuda.en_juicio, EstadoDeuda.concursal])
def test_deuda_judicial_bloquea_la_gestion(estado):
    decision = evaluar_gestion(Canal.llamada, AHORA, [], estado)
    assert not decision.permitida
    assert decision.codigo == "deuda_judicial"


def test_sin_deuda_pendiente_bloquea_la_gestion():
    decision = evaluar_gestion(Canal.llamada, AHORA, [], EstadoDeuda.pagada)
    assert decision == Decision(False, "sin_deuda", "El titular no tiene deudas pendientes.")


def test_ahora_requiere_zona_horaria():
    with pytest.raises(ValueError):
        evaluar_gestion(Canal.sms, AHORA.replace(tzinfo=None), [], EstadoDeuda.morosa)
