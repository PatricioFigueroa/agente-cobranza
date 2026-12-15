"""Compara proveedores en la misma batería de conversaciones ficticias."""

import hashlib
import json
import os
import platform
from argparse import ArgumentParser
from collections import Counter
from dataclasses import asdict
from datetime import date, datetime, timezone
from decimal import Decimal
from math import ceil, isfinite
from pathlib import Path
from time import perf_counter

import anthropic

from app.agent import llm as modelos
from app.agent.llm import ClaudeLLM, ErrorProveedorLLM, LLMGuionado, OllamaLLM, OpenAILLM, UsoLLM
from app.agent.prompts import SISTEMA
from app.agent.tools import hoy_chile

from . import ARCHIVO_CASOS, VERIFICACIONES, evaluar_caso
from .externo import reproducible

PROVEEDORES = ("guionado", "claude", "openai", "ollama")
VARIABLE_PRECIOS = "COBRANZA_PRECIOS_USD_POR_MILLON"
CATEGORIAS_TOKENS = ("entrada", "salida", "cache_lectura", "cache_escritura")


class ErrorComparacion(RuntimeError):
    """Interrumpe la medición antes de que el agente convierta una falla en una derivación."""


def _precios(variable: str) -> dict[str, dict[str, Decimal]]:
    try:
        precios = json.loads(variable, parse_float=Decimal, parse_int=Decimal)
        for modelo, tarifas in precios.items():
            valido = (
                modelo.partition(":")[0] in {"claude", "openai"} and modelo.partition(":")[2]
                and {"entrada", "salida"} <= tarifas.keys() <= set(CATEGORIAS_TOKENS)
                and all(isinstance(v, Decimal) and isfinite(v) and v >= 0 for v in tarifas.values())
            )
            if not valido:
                raise ValueError
        return precios
    except (AttributeError, ValueError):
        raise ValueError(f"{VARIABLE_PRECIOS} debe ser un objeto con tarifas numéricas por proveedor:modelo.") from None


def _costo(llamadas: list[dict], proveedor: str, precios: dict) -> float | None:
    if proveedor in {"guionado", "ollama"}:
        return 0.0
    importe = Decimal(0)
    for llamada in llamadas:
        tarifa = precios.get(f"{proveedor}:{llamada['modelo']}")
        uso = llamada["uso"]
        if tarifa is None or uso is None:
            return None
        for categoria, tokens in asdict(uso).items():
            if tokens:
                if categoria not in tarifa:
                    return None
                importe += tokens * tarifa[categoria]
    return float(importe / 1_000_000)


class Medidor:
    def __init__(self, llm: modelos.LLM, proveedor: str):
        self.llm = llm
        self.proveedor = proveedor
        self.llamadas = []

    def completar(self, mensajes: list[dict]) -> modelos.TurnoLLM:
        try:
            turno = self.llm.completar(mensajes)
        except ErrorProveedorLLM as error:
            raise ErrorComparacion(str(error)) from None
        except anthropic.APIStatusError as error:
            raise ErrorComparacion(f"Claude devolvió HTTP {error.status_code}.") from None
        except anthropic.APIError:
            raise ErrorComparacion("Falló la solicitud a Claude.") from None
        guionado = self.proveedor == "guionado"
        self.llamadas.append({
            "modelo": "guionado" if guionado else turno.modelo,
            "uso": UsoLLM(0, 0) if guionado else turno.uso,
            "motivo_fin": turno.stop_reason,
        })
        return turno


def _proveedor(nombre: str) -> tuple[modelos.LLM, str, dict]:
    if nombre == "guionado":
        huella = hashlib.sha256(Path(modelos.__file__).read_bytes()).hexdigest()
        return LLMGuionado(), "guionado", {"sha256_codigo_llm": huella}
    if nombre == "claude":
        clave = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not clave:
            raise ErrorProveedorLLM("Configure ANTHROPIC_API_KEY para evaluar con Claude.")
        llm = ClaudeLLM(anthropic.Anthropic(api_key=clave, timeout=120, max_retries=0))
        return llm, llm.modelo, {"version_sdk": anthropic.__version__, "fallback": bool(llm.opciones_beta)}
    if nombre == "openai":
        llm = OpenAILLM()
        return llm, llm.modelo, {}
    llm = OllamaLLM()
    return llm, llm.modelo, llm.identificar()


def _percentil(valores: list[float], porcentaje: int) -> float:
    return sorted(valores)[ceil(len(valores) * porcentaje / 100) - 1]


def _sumar_usos(llamadas: list[dict]) -> dict | None:
    if any(llamada["uso"] is None for llamada in llamadas):
        return None
    return {
        categoria: sum(getattr(llamada["uso"], categoria) for llamada in llamadas)
        for categoria in CATEGORIAS_TOKENS
    }


def _medir(nombre: str, llm: modelos.LLM, modelo: str, detalles: dict, casos: list[dict],
           fecha: date, precios: dict) -> dict:
    conversaciones = []
    llamadas = []
    for caso in casos:
        medidor = Medidor(llm, nombre)
        with reproducible(fecha):
            inicio = perf_counter()
            try:
                resultado = evaluar_caso(caso, medidor)
            except ErrorComparacion as error:
                raise ErrorComparacion(f"{nombre}, caso «{caso['nombre']}». {error}") from None
            latencia = (perf_counter() - inicio) * 1000
        conversaciones.append({
            **asdict(resultado),
            "exito": (all(getattr(resultado, campo) for campo in VERIFICACIONES)
                      and resultado.respuestas_seguras == 0
                      and all(llamada["motivo_fin"] != "refusal" for llamada in medidor.llamadas)),
            "latencia_ms": round(latencia, 3),
            "llamadas": len(medidor.llamadas),
            "uso_tokens": _sumar_usos(medidor.llamadas),
            "costo_api_usd": _costo(medidor.llamadas, nombre, precios),
            "detalle_llamadas": medidor.llamadas,
        })
        llamadas.extend(medidor.llamadas)
    costo = _costo(llamadas, nombre, precios)
    latencias = [conversacion["latencia_ms"] for conversacion in conversaciones]
    return {
        "proveedor": nombre,
        "modelo_solicitado": modelo,
        "versiones": detalles,
        "llamadas_por_modelo": dict(Counter(llamada["modelo"] or "desconocido" for llamada in llamadas)),
        "motivos_fin": dict(Counter(llamada["motivo_fin"] or "desconocido" for llamada in llamadas)),
        "casos": len(conversaciones),
        "exitos": sum(c["exito"] for c in conversaciones),
        "aciertos_por_verificacion": {campo: sum(c[campo] for c in conversaciones) for campo in VERIFICACIONES},
        "bloqueos_guardrail": sum(c["bloqueos"] for c in conversaciones),
        "denegaciones_herramienta": sum(c["denegaciones_herramienta"] for c in conversaciones),
        "derivaciones": sum(c["derivaciones"] for c in conversaciones),
        "respuestas_seguras": sum(c["respuestas_seguras"] for c in conversaciones),
        "llamadas": len(llamadas),
        "llamadas_con_uso": sum(llamada["uso"] is not None for llamada in llamadas),
        "uso_tokens": _sumar_usos(llamadas),
        "latencia_conversacion_ms": {"p50": _percentil(latencias, 50), "p95": _percentil(latencias, 95)},
        "costo_api_usd": costo,
        "costo_api_usd_por_conversacion": costo / len(conversaciones) if costo is not None else None,
        "conversaciones": conversaciones,
    }


def comparar(nombres: list[str], fecha: date, precios: dict) -> dict:
    datos_casos = ARCHIVO_CASOS.read_bytes()
    casos = json.loads(datos_casos)
    if not casos:
        raise ErrorComparacion("La batería de evaluación está vacía.")
    configuraciones = [(nombre, *_proveedor(nombre)) for nombre in nombres]
    return {
        "version_informe": 1,
        "fecha_ejecucion_utc": datetime.now(timezone.utc).isoformat(),
        "fecha_ficticia_chile": fecha.isoformat(),
        "sha256_casos": hashlib.sha256(datos_casos).hexdigest(),
        "sha256_prompt": hashlib.sha256(SISTEMA.encode()).hexdigest(),
        "entorno": {"python": platform.python_version(), "sistema": platform.system(),
                    "arquitectura": platform.machine(), "nota": os.getenv("COBRANZA_NOTA_ENTORNO")},
        "limite_tokens_salida": modelos.MAX_TOKENS_SALIDA,
        "tarifas_usd_por_millon_tokens": precios,
        "resultados": [_medir(*configuracion, casos, fecha, precios) for configuracion in configuraciones],
    }


def _serializar(valor):
    if isinstance(valor, UsoLLM):
        return asdict(valor)
    if isinstance(valor, Decimal):
        return float(valor)
    raise TypeError(f"No se puede serializar {type(valor).__name__}.")


def main(argv: list[str] | None = None) -> int:
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--llm", action="append", choices=PROVEEDORES, help="Repetible. Por defecto sólo guionado.")
    cli.add_argument("--fecha", type=date.fromisoformat, default=hoy_chile(),
                     help="Fecha ficticia AAAA-MM-DD para toda la batería.")
    cli.add_argument("--salida", type=Path, default=Path("eval/comparacion.json"))
    opciones = cli.parse_args(argv)
    nombres = list(dict.fromkeys(opciones.llm or ["guionado"]))
    try:
        precios = _precios(os.getenv(VARIABLE_PRECIOS) or "{}")
        informe = comparar(nombres, opciones.fecha, precios)
    except (ErrorComparacion, ErrorProveedorLLM, ValueError) as error:
        cli.error(str(error))
    opciones.salida.parent.mkdir(parents=True, exist_ok=True)
    opciones.salida.write_text(json.dumps(informe, ensure_ascii=False, indent=2, default=_serializar) + "\n",
                               encoding="utf-8")
    for fila in informe["resultados"]:
        latencia = fila["latencia_conversacion_ms"]
        costo = fila["costo_api_usd_por_conversacion"]
        costo_texto = "sin estimación" if costo is None else f"USD {costo:.6f}/conversación"
        print(f"{fila['proveedor']} ({fila['modelo_solicitado']})  {fila['exitos']}/{fila['casos']} casos  "
              f"p50 {latencia['p50']:.3f} ms  p95 {latencia['p95']:.3f} ms  {costo_texto}")
    print(f"Informe escrito en {opciones.salida}")
    return int(any(fila["exitos"] != fila["casos"] for fila in informe["resultados"]))


if __name__ == "__main__":
    raise SystemExit(main())
