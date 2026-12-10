import sys
from datetime import datetime, time, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .compliance import SANTIAGO, en_utc
from .db import SessionLocal
from .models import Canal, Deuda, Deudor, EstadoDeuda, Gestion, LinkPago, Mensaje, Promesa, ahora_utc


def rut_con_verificador(numero: int) -> str:
    total = sum(int(digito) * (2 + posicion % 6) for posicion, digito in enumerate(reversed(str(numero))))
    verificador = (11 - total % 11) % 11
    return f"{numero}-{'K' if verificador == 10 else verificador}"


def sembrar(session: Session) -> None:
    for modelo in (Mensaje, Gestion, Promesa, LinkPago, Deuda, Deudor):
        session.execute(delete(modelo))

    ahora = ahora_utc()
    hoy = ahora.astimezone(SANTIAGO).date()
    # Acreedores y personas ficticios; los RUT son números inventados con dígito verificador válido.
    perfiles = [
        ("Alma Prado Vega", 15_482_317, [("Banco Andino", "Tarjeta de crédito", EstadoDeuda.al_dia, -12, 155_000, 31_000)]),
        ("Bruno Mella Ríos", 18_903_554, [("Tienda Pacífico", "Crédito en cuotas", EstadoDeuda.morosa, 5, 89_500, 18_000)]),
        ("Clara Nieves Soto", 12_667_908, [("Caja Los Aromos", "Crédito social", EstadoDeuda.morosa, 19, 240_000, 48_000)]),
        ("Darío Lagos Vera", 16_215_043, [
            ("Banco Andino", "Crédito de consumo", EstadoDeuda.morosa, 42, 370_000, 74_000),
            ("Tienda Pacífico", "Tarjeta de tienda", EstadoDeuda.morosa, 27, 64_900, 15_000),
        ]),
        ("Elisa Fuentes Mora", 9_874_120, [("Financiera Cumbre", "Crédito automotriz", EstadoDeuda.morosa, 94, 690_000, 115_000)]),
        ("Felipe Rivas Luna", 14_051_776, [("Banco Andino", "Línea de crédito", EstadoDeuda.en_juicio, 148, 925_000, 150_000)]),
        ("Gala Leiva Pino", 11_390_452, [("Financiera Cumbre", "Crédito de consumo", EstadoDeuda.concursal, 183, 1_250_000, 180_000)]),
        ("Hugo Vidal Paz", 20_118_639, [("Caja Los Aromos", "Crédito social", EstadoDeuda.pagada, 0, 0, 0)]),
    ]
    deudores = []
    for numero, (nombre, rut, deudas) in enumerate(perfiles, start=1):
        deudor = Deudor(
            nombre=nombre,
            rut=rut_con_verificador(rut),
            telefono=f"+5690000{numero:04d}",
            email=f"deudor{numero}@ejemplo.invalid",
            deudas=[
                Deuda(
                    acreedor=acreedor,
                    producto=producto,
                    monto_original=saldo + 65_000,
                    saldo=saldo,
                    cuota_minima=cuota,
                    vencimiento=hoy - timedelta(days=mora),
                    estado=estado,
                )
                for acreedor, producto, estado, mora, saldo, cuota in deudas
            ],
        )
        deudores.append(deudor)

    horarios = []
    for dias in range(7):
        fecha = hoy - timedelta(days=dias)
        contacto = en_utc(datetime.combine(fecha, time(10), SANTIAGO))
        if fecha.weekday() < 6 and contacto <= ahora:
            horarios.append(contacto)

    reciente = horarios[0]
    anterior = next(fecha for fecha in horarios if reciente - fecha >= timedelta(days=2))
    deudores[1].gestiones.append(Gestion(canal=Canal.llamada, creada_en=reciente))
    deudores[2].gestiones.extend([
        Gestion(canal=Canal.sms, creada_en=anterior),
        Gestion(canal=Canal.email, creada_en=reciente),
    ])
    session.add_all(deudores)


def main(argumentos: list[str], fabrica=SessionLocal) -> None:
    with fabrica.begin() as session:
        # Docker la usa al arrancar con --si-vacia para no borrar las conversaciones en cada reinicio.
        if "--si-vacia" in argumentos and session.scalar(select(Deudor.id).limit(1)) is not None:
            return
        sembrar(session)


if __name__ == "__main__":
    main(sys.argv[1:])
