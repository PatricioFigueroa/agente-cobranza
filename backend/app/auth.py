from hmac import compare_digest
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import configuracion_acceso
from .schemas import SesionOperador


Credencial = Annotated[
    HTTPAuthorizationCredentials | None,
    Depends(HTTPBearer(auto_error=False)),
]


def autenticar(credencial: Credencial, response: Response) -> SesionOperador:
    response.headers["Cache-Control"] = "no-store"
    try:
        operador, lectura = configuracion_acceso()
    except ValueError:
        raise HTTPException(503, "La configuración de acceso está incompleta.") from None

    if not operador:
        return SesionOperador(rol="operador", autenticacion_requerida=False)

    presentado = credencial.credentials.encode("utf-8") if credencial else b""
    if compare_digest(presentado, operador.encode("ascii")):
        rol: Literal["operador", "lectura"] = "operador"
    elif compare_digest(presentado, lectura.encode("ascii")):
        rol = "lectura"
    else:
        raise HTTPException(401, "Se requiere un token válido.", headers={"WWW-Authenticate": "Bearer"})
    return SesionOperador(rol=rol, autenticacion_requerida=True)


Identidad = Annotated[SesionOperador, Depends(autenticar)]


def exigir_operador(identidad: Identidad) -> None:
    if identidad.rol != "operador":
        raise HTTPException(403, "Se requiere el rol operador.")
