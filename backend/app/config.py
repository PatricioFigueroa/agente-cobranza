import os
import re


def anthropic_api_key() -> str:
    return os.getenv("ANTHROPIC_API_KEY", "").strip()


ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")
CORS_ORIGINS = [
    origen.strip()
    for origen in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
    if origen.strip()
]


def configuracion_acceso() -> tuple[str, str]:
    requerido = os.getenv("COBRANZA_AUTH_REQUIRED", "0")
    operador = os.getenv("COBRANZA_TOKEN_OPERADOR", "")
    lectura = os.getenv("COBRANZA_TOKEN_LECTURA", "")
    if requerido == "0" and not operador and not lectura:
        return "", ""
    if (
        requerido not in {"0", "1"}
        or operador == lectura
        or any(not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token) for token in (operador, lectura))
    ):
        raise ValueError("Se requieren dos tokens de acceso distintos.")
    return operador, lectura


def redis_url() -> str:
    return os.getenv("COBRANZA_REDIS_URL", "").strip()
