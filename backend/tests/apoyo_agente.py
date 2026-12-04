from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Deuda, Deudor, EstadoDeuda


@pytest.fixture
def sesion_agente():
    motor = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(motor)
    try:
        with Session(motor) as sesion:
            for deudor_id, saldo in [(1, 12345), (2, 987654)]:
                sesion.add(Deudor(
                    id=deudor_id, nombre=f"Persona {deudor_id}", rut=f"12345678-{deudor_id}",
                    telefono=f"+5691234567{deudor_id}", email=f"persona{deudor_id}@example.com",
                ))
                sesion.add(Deuda(
                    id=deudor_id, deudor_id=deudor_id, acreedor=f"Acreedor {deudor_id}",
                    producto="Crédito", monto_original=saldo + 1000, saldo=saldo,
                    cuota_minima=1000, vencimiento=date(2026, 1, 1), estado=EstadoDeuda.morosa,
                ))
            sesion.commit()
            yield sesion
    finally:
        motor.dispose()
