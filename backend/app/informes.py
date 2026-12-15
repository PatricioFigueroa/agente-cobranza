from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from time import time
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from .config import redis_url
from .schemas import InformeCartera


if TYPE_CHECKING:
    from redis import Redis


FLUJO = "cobranza:informes:v1"
GRUPO = "trabajadores"
VIGENCIA = 3600
LIMITE_PENDIENTES = 100
REINTENTAR_TRAS_MS = 60_000


class ColaNoDisponible(Exception):
    pass


def _clave(informe_id: UUID) -> str:
    return f"{FLUJO}:{informe_id}"


@lru_cache(maxsize=1)
def _cliente(url: str) -> "Redis":
    from redis import Redis

    return Redis.from_url(url, decode_responses=True, socket_connect_timeout=2, socket_timeout=3)


@contextmanager
def cola_informes() -> Iterator["Redis"]:
    url = redis_url()
    if not url:
        raise ColaNoDisponible("Los informes en segundo plano están desactivados.")
    try:
        from redis.exceptions import RedisError
    except ImportError:
        raise ColaNoDisponible("La cola de informes no está disponible.") from None

    try:
        conexion = _cliente(url)
    except (ValueError, RedisError):
        raise ColaNoDisponible("La cola de informes no está disponible.") from None

    try:
        yield conexion
    except RedisError:
        raise ColaNoDisponible("La cola de informes no está disponible.") from None


def encolar(conexion) -> InformeCartera:
    from redis.exceptions import WatchError

    informe = InformeCartera(id=uuid4(), estado="pendiente")
    expirados_antes = int((time() - VIGENCIA) * 1000)
    conexion.xtrim(FLUJO, minid=f"{expirados_antes}-0", approximate=False)
    for _ in range(3):
        with conexion.pipeline() as transaccion:
            try:
                transaccion.watch(FLUJO)
                if transaccion.xlen(FLUJO) >= LIMITE_PENDIENTES:
                    raise ColaNoDisponible("La cola de informes está llena.")
                transaccion.multi()
                transaccion.set(_clave(informe.id), informe.model_dump_json(), ex=VIGENCIA)
                transaccion.xadd(FLUJO, {"id": str(informe.id)})
                transaccion.execute()
                return informe
            except WatchError:
                continue
    raise ColaNoDisponible("La cola de informes está ocupada.")


def consultar(conexion, informe_id: UUID) -> InformeCartera | None:
    datos = conexion.get(_clave(informe_id))
    return InformeCartera.model_validate_json(datos) if datos else None


def inicializar_grupo(conexion) -> None:
    from redis.exceptions import ResponseError

    try:
        conexion.xgroup_create(FLUJO, GRUPO, id="0-0", mkstream=True)
    except ResponseError as error:
        if not str(error).startswith("BUSYGROUP"):
            raise


def recibir(conexion, nombre: str):
    # Redis vuelve a entregar trabajos abandonados si el proceso termina antes del ACK.
    _, recuperados, _ = conexion.xautoclaim(FLUJO, GRUPO, nombre, REINTENTAR_TRAS_MS, count=1)
    if recuperados:
        return recuperados[0]
    entregas = conexion.xreadgroup(GRUPO, nombre, {FLUJO: ">"}, count=1, block=1000)
    if entregas:
        return entregas[0][1][0]
    return None


def confirmar(conexion, mensaje_id: str, informe: InformeCartera) -> None:
    from redis.exceptions import WatchError

    # Respeta la primera finalización si otro trabajador recuperó el mismo informe.
    with conexion.pipeline() as transaccion:
        while True:
            clave = _clave(informe.id)
            try:
                transaccion.watch(clave)
                anterior = consultar(transaccion, informe.id)
                transaccion.multi()
                if anterior and anterior.estado == "pendiente":
                    transaccion.set(clave, informe.model_dump_json(), keepttl=True, xx=True)
                transaccion.xack(FLUJO, GRUPO, mensaje_id)
                transaccion.xdel(FLUJO, mensaje_id)
                transaccion.execute()
                return
            except WatchError:
                continue
