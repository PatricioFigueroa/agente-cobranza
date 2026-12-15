from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from .models import Deuda, Deudor, EstadoDeuda, EstadoPromesa, Gestion, Promesa
from .schemas import ConteosCartera


GRAVEDAD = {
    EstadoDeuda.pagada: 0,
    EstadoDeuda.al_dia: 1,
    EstadoDeuda.morosa: 2,
    EstadoDeuda.en_juicio: 3,
    EstadoDeuda.concursal: 4,
}


def estado_deudor(deudor: Deudor) -> EstadoDeuda:
    return max((deuda.estado for deuda in deudor.deudas), key=GRAVEDAD.__getitem__, default=EstadoDeuda.pagada)


def contar_cartera(session: Session) -> ConteosCartera:
    por_deudor = (
        select(
            Deudor.derivada,
            func.coalesce(func.max(case(GRAVEDAD, value=Deuda.estado)), GRAVEDAD[EstadoDeuda.pagada]).label("gravedad"),
            func.coalesce(func.sum(Deuda.saldo), 0).label("saldo"),
        )
        .select_from(Deudor)
        .outerjoin(Deuda, Deuda.deudor_id == Deudor.id)
        .group_by(Deudor.id, Deudor.derivada)
        .subquery()
    )
    vigentes = select(func.count()).select_from(Promesa).where(Promesa.estado == EstadoPromesa.vigente)
    gestiones = select(func.count()).select_from(Gestion)
    conteos = session.execute(
        select(
            func.count().label("total_deudores"),
            func.coalesce(func.sum(por_deudor.c.saldo), 0).label("saldo_total"),
            func.count().filter(por_deudor.c.derivada).label("derivadas"),
            vigentes.scalar_subquery().label("promesas_vigentes"),
            gestiones.scalar_subquery().label("gestiones"),
            *(
                func.count().filter(por_deudor.c.gravedad == gravedad).label(estado.value)
                for estado, gravedad in GRAVEDAD.items()
            ),
        ).select_from(por_deudor)
    ).mappings().one()
    return ConteosCartera(
        total_deudores=conteos["total_deudores"],
        saldo_total=conteos["saldo_total"],
        deudores_por_estado={estado: conteos[estado.value] for estado in EstadoDeuda},
        derivadas=conteos["derivadas"],
        promesas_vigentes=conteos["promesas_vigentes"],
        gestiones=conteos["gestiones"],
    )
