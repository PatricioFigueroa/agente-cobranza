from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.models import Deudor, Mensaje, Rol
from app.seed import main


def test_si_vacia_conserva_las_conversaciones_y_sin_opcion_reinicia(engine):
    fabrica = sessionmaker(bind=engine)
    main(["--si-vacia"], fabrica)
    with fabrica.begin() as sesion:
        deudores = sesion.scalar(select(func.count(Deudor.id)))
        sesion.add(Mensaje(deudor_id=sesion.scalar(select(Deudor.id).limit(1)), rol=Rol.deudor, texto="Hola"))

    main(["--si-vacia"], fabrica)
    with fabrica() as sesion:
        assert deudores > 0
        assert sesion.scalar(select(func.count(Deudor.id))) == deudores
        assert sesion.scalars(select(Mensaje.texto)).all() == ["Hola"]

    main([], fabrica)
    with fabrica() as sesion:
        assert sesion.scalars(select(Mensaje.texto)).all() == []
