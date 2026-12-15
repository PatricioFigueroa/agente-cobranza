from datetime import date, datetime, timedelta
from secrets import token_urlsafe
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Deuda, Deudor, EstadoDeuda, EstadoPromesa, LinkPago, Promesa

SANTIAGO = ZoneInfo("America/Santiago")
ESTADOS_SIN_LINK = {EstadoDeuda.en_juicio, EstadoDeuda.concursal, EstadoDeuda.pagada}
TIPOS_JSON = {"integer": int, "string": str}


def hoy_chile() -> date:
    return datetime.now(SANTIAGO).date()


def _esquema(nombre: str, descripcion: str, **tipos: str) -> dict:
    return {
        "name": nombre,
        "description": descripcion,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {clave: {"type": tipo} for clave, tipo in tipos.items()},
            "required": list(tipos),
            "additionalProperties": False,
        },
    }


ESQUEMAS = [
    _esquema("consultar_deudas", "Consulta las deudas del titular de esta conversación."),
    _esquema(
        "generar_link_pago", "Genera un enlace de pago por un monto indicado en pesos enteros.",
        deuda_id="integer", monto="integer",
    ),
    _esquema(
        "registrar_promesa", "Registra el monto en pesos enteros y la fecha acordada (AAAA-MM-DD).",
        deuda_id="integer", monto="integer", fecha="string",
    ),
    _esquema("derivar_a_humano", "Entrega la conversación a un ejecutivo.", motivo="string"),
]
ESQUEMAS_POR_NOMBRE = {esquema["name"]: esquema for esquema in ESQUEMAS}


class ErrorHerramienta(ValueError):
    pass


class Herramientas:
    def __init__(self, session: Session, deudor: Deudor):
        self.session = session
        self.deudor = deudor
        self.deudor_id = deudor.id
        self.hoy = hoy_chile()

    def ejecutar(self, nombre: str, argumentos: object) -> dict:
        esquema = ESQUEMAS_POR_NOMBRE.get(nombre)
        if esquema is None:
            raise ErrorHerramienta("La herramienta solicitada no está disponible.")
        propiedades = esquema["input_schema"]["properties"]
        if not isinstance(argumentos, dict) or argumentos.keys() != propiedades.keys():
            raise ErrorHerramienta("Los argumentos no coinciden con los requeridos por la herramienta.")
        if any(type(argumentos[clave]) is not TIPOS_JSON[prop["type"]] for clave, prop in propiedades.items()):
            raise ErrorHerramienta("Los argumentos deben respetar los tipos indicados para la herramienta.")
        if self.deudor.derivada:
            raise ErrorHerramienta("La conversación ya está a cargo de un ejecutivo.")
        return getattr(self, nombre)(**argumentos)

    def consultar_deudas(self) -> dict:
        deudas = self.session.scalars(
            select(Deuda).where(Deuda.deudor_id == self.deudor_id).order_by(Deuda.id)
        )
        return {"deudas": [
            {
                "deuda_id": deuda.id,
                "acreedor": deuda.acreedor,
                "producto": deuda.producto,
                "saldo": deuda.saldo,
                "cuota_minima": deuda.cuota_minima,
                "monto_original": deuda.monto_original,
                "vencimiento": deuda.vencimiento.isoformat(),
                "dias_mora": 0 if deuda.estado == EstadoDeuda.pagada else max(0, (self.hoy - deuda.vencimiento).days),
                "estado": str(deuda.estado),
            }
            for deuda in deudas
        ]}

    def _deuda(self, deuda_id: int) -> Deuda:
        deuda = self.session.scalar(
            select(Deuda)
            .where(Deuda.id == deuda_id, Deuda.deudor_id == self.deudor_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if deuda is None:
            raise ErrorHerramienta("La deuda no está disponible en esta conversación.")
        return deuda

    def generar_link_pago(self, deuda_id: int, monto: int) -> dict:
        deuda = self._deuda(deuda_id)
        if deuda.estado in ESTADOS_SIN_LINK:
            raise ErrorHerramienta("Esta deuda no admite pagos por enlace.")
        minimo = min(deuda.cuota_minima, deuda.saldo)
        if monto <= 0 or not minimo <= monto <= deuda.saldo:
            raise ErrorHerramienta("El monto debe estar entre el mínimo de pago y el saldo disponible.")
        link = LinkPago(deuda_id=deuda.id, monto=monto, token=token_urlsafe(8))
        self.session.add(link)
        return {
            "deuda_id": deuda.id, "acreedor": deuda.acreedor, "producto": deuda.producto,
            "monto": link.monto, "url": link.url,
        }

    def registrar_promesa(self, deuda_id: int, monto: int, fecha: str) -> dict:
        deuda = self._deuda(deuda_id)
        # Las mismas deudas que no admiten link tampoco se gestionan con compromisos.
        if deuda.estado in ESTADOS_SIN_LINK:
            raise ErrorHerramienta("Esta deuda no admite compromisos de pago.")
        minimo = min(deuda.cuota_minima, deuda.saldo)
        if monto <= 0 or not minimo <= monto <= deuda.saldo:
            raise ErrorHerramienta("El compromiso debe estar entre el mínimo de pago y el saldo.")
        try:
            fecha_compromiso = date.fromisoformat(fecha)
        except ValueError:
            raise ErrorHerramienta("Indique una fecha válida en formato AAAA-MM-DD.") from None
        if fecha != fecha_compromiso.isoformat():
            raise ErrorHerramienta("Indique una fecha válida en formato AAAA-MM-DD.")
        if not self.hoy < fecha_compromiso <= self.hoy + timedelta(days=30):
            raise ErrorHerramienta("La fecha debe estar entre mañana y los próximos treinta días.")

        vigentes = self.session.scalars(select(Promesa).where(
            Promesa.deuda_id == deuda.id, Promesa.estado == EstadoPromesa.vigente,
        ))
        for promesa in vigentes:
            promesa.estado = EstadoPromesa.reemplazada
        self.session.add(Promesa(deuda_id=deuda.id, monto=monto, fecha_compromiso=fecha_compromiso))
        return {
            "deuda_id": deuda.id, "acreedor": deuda.acreedor, "producto": deuda.producto,
            "monto": monto, "fecha_compromiso": fecha_compromiso.isoformat(),
        }

    def derivar_a_humano(self, motivo: str) -> dict:
        if not motivo.strip():
            raise ErrorHerramienta("Indique el motivo de la derivación.")
        self.deudor.derivada = True
        return {"derivada": True}
