from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from .models import Canal, EstadoDeuda, Gestion


SANTIAGO = ZoneInfo("America/Santiago")
LLAMADAS_Y_VISITAS = frozenset({Canal.llamada, Canal.visita})
MENSAJES = frozenset({Canal.sms, Canal.email, Canal.whatsapp})
# El art. 37 remite al art. 59 del CPC: son días hábiles los no feriados.
# shortcut: feriados nacionales fijos 2026-2027, sin regionales ni elecciones; actualizar cada año.
FERIADOS = frozenset(date.fromisoformat(dia) for dia in (
    "2026-01-01", "2026-04-03", "2026-04-04", "2026-05-01", "2026-05-21", "2026-06-21", "2026-06-29",
    "2026-07-16", "2026-08-15", "2026-09-18", "2026-09-19", "2026-10-12", "2026-10-31", "2026-11-01",
    "2026-12-08", "2026-12-25",
    "2027-01-01", "2027-03-26", "2027-03-27", "2027-05-01", "2027-05-21", "2027-06-21", "2027-06-28",
    "2027-07-16", "2027-08-15", "2027-09-17", "2027-09-18", "2027-09-19", "2027-10-11", "2027-10-31",
    "2027-11-01", "2027-12-08", "2027-12-25",
))


@dataclass(frozen=True)
class Politica:
    # Verificar reglamento para confirmar días y horas hábiles antes de usar en producción.
    dias_habiles: frozenset[int] = frozenset(range(6))
    feriados: frozenset[date] = FERIADOS
    inicio: time = time(8)
    fin: time = time(20)
    ventana: timedelta = timedelta(days=7)
    limite_llamadas_visitas: int = 1
    limite_mensajes: int = 2
    separacion_minima: timedelta = timedelta(hours=48)


POLITICA = Politica()


@dataclass(frozen=True)
class Decision:
    permitida: bool
    codigo: str | None
    motivo: str | None


def en_utc(fecha: datetime) -> datetime:
    # SQLite devuelve sin zona las fechas que la aplicación guardó en UTC.
    if fecha.utcoffset() is None:
        return fecha.replace(tzinfo=timezone.utc)
    return fecha.astimezone(timezone.utc)


def evaluar_gestion(
    canal: Canal,
    ahora: datetime,
    previas: list[Gestion],
    estado_deuda: EstadoDeuda,
    politica: Politica = POLITICA,
) -> Decision:
    if ahora.utcoffset() is None:
        raise ValueError("La fecha de la gestión debe incluir una zona horaria.")

    if estado_deuda in {EstadoDeuda.en_juicio, EstadoDeuda.concursal}:
        return Decision(False, "deuda_judicial", "La deuda está en juicio o en un procedimiento concursal.")
    if estado_deuda == EstadoDeuda.pagada:
        return Decision(False, "sin_deuda", "El titular no tiene deudas pendientes.")

    local = ahora.astimezone(SANTIAGO)
    if (local.weekday() not in politica.dias_habiles or local.date() in politica.feriados
            or not politica.inicio <= local.time() < politica.fin):
        return Decision(False, "horario_inhabil", "La gestión está fuera del horario hábil de cobranza.")

    ahora = en_utc(ahora)
    inicio_ventana = ahora - politica.ventana
    es_llamada_o_visita = canal in LLAMADAS_Y_VISITAS
    grupo = LLAMADAS_Y_VISITAS if es_llamada_o_visita else MENSAJES
    fechas = [en_utc(gestion.creada_en) for gestion in previas if gestion.canal in grupo]
    recientes = [fecha for fecha in fechas if inicio_ventana < fecha <= ahora]

    if es_llamada_o_visita:
        if len(recientes) >= politica.limite_llamadas_visitas:
            return Decision(False, "limite_llamadas_visitas", "Se alcanzó el límite de llamadas y visitas.")
    else:
        if len(recientes) >= politica.limite_mensajes:
            return Decision(False, "limite_mensajes", "Se alcanzó el límite de mensajes de cobranza.")
        ultima = max((fecha for fecha in fechas if fecha <= ahora), default=None)
        if ultima is not None and ahora - ultima < politica.separacion_minima:
            return Decision(False, "separacion_minima", "Aún no se cumple el plazo mínimo entre mensajes.")

    return Decision(True, None, None)
