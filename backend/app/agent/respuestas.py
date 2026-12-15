import json
from collections import Counter
from dataclasses import dataclass
from datetime import date

from .guardrails import detectar_bloqueo
from .prompts import MENSAJES_NEUTROS
from .tools import ESTADOS_SIN_LINK


CONCEPTOS_CONSULTA = {
    "saldo": "Saldo", "cuota_minima": "Cuota mínima", "monto_original": "Monto original",
    "vencimiento": "Vencimiento",
}
CONCEPTOS_ESCRITURA = {"link_pago": "generar_link_pago", "promesa": "registrar_promesa"}
ESCRITURAS = frozenset(CONCEPTOS_ESCRITURA.values())
SIN_REGISTROS = {"sin_deudas", "sin_deuda_pagable"}
ERROR_RESPUESTA = "La respuesta no pudo vincularse con los resultados de las herramientas del turno."


@dataclass(frozen=True)
class ResultadoHerramienta:
    nombre: str
    datos: dict


class ErrorRespuesta(ValueError):
    def __init__(self, motivo: str = ERROR_RESPUESTA):
        super().__init__(motivo)


def _objeto_sin_duplicados(pares: list[tuple[str, object]]) -> dict:
    objeto = dict(pares)
    if len(objeto) != len(pares):
        raise ErrorRespuesta()
    return objeto


def _pesos(monto: int) -> str:
    return "$" + f"{monto:,}".replace(",", ".")


def _fecha(valor: str) -> str:
    return date.fromisoformat(valor).strftime("%d-%m-%Y")


def _deuda(datos: dict) -> str:
    return f"{datos['producto']} ({datos['acreedor']})"


def _renderizar_consulta(concepto: str, datos: dict) -> str:
    valor = _fecha(datos[concepto]) if concepto == "vencimiento" else _pesos(datos[concepto])
    return f"{CONCEPTOS_CONSULTA[concepto]} de {_deuda(datos)}: {valor}."


def _renderizar_ausencia(concepto: str, datos: dict) -> str:
    deudas = datos["deudas"]
    if concepto == "sin_deudas" and not deudas:
        return "No hay deudas registradas a su nombre."
    if concepto == "sin_deuda_pagable" and all(d["estado"] in ESTADOS_SIN_LINK or d["saldo"] <= 0 for d in deudas):
        return "No hay una deuda disponible para esta solicitud."
    raise ErrorRespuesta()


def _renderizar_escritura(concepto: str, datos: dict) -> str:
    monto = _pesos(datos["monto"])
    if concepto == "link_pago":
        return f"Puede pagar {monto} de {_deuda(datos)} en {datos['url']}"
    return f"Registré su compromiso de {_deuda(datos)} por {monto} para el {_fecha(datos['fecha_compromiso'])}."


def renderizar_respuesta(texto: str, resultados: dict[str, ResultadoHerramienta], errores: set[str]) -> str:
    escrituras = {ref for ref, resultado in resultados.items() if resultado.nombre in ESCRITURAS}
    if not escrituras and (texto in MENSAJES_NEUTROS or texto in errores):
        bloqueo = detectar_bloqueo(texto, set())
        if bloqueo:
            raise ErrorRespuesta(bloqueo)
        return texto

    try:
        respuesta = json.loads(texto, object_pairs_hook=_objeto_sin_duplicados)
    except (ValueError, RecursionError):
        raise ErrorRespuesta(detectar_bloqueo(texto, set()) or ERROR_RESPUESTA) from None
    if not isinstance(respuesta, dict) or set(respuesta) != {"hechos"}:
        raise ErrorRespuesta()
    hechos = respuesta["hechos"]
    if not isinstance(hechos, list) or not hechos:
        raise ErrorRespuesta()

    promesas = Counter(
        resultado.datos["deuda_id"] for resultado in resultados.values() if resultado.nombre == "registrar_promesa"
    )
    if any(cantidad > 1 for cantidad in promesas.values()):
        raise ErrorRespuesta()

    lineas = []
    montos = set()
    enlaces = set()
    vistos = set()
    confirmadas = set()
    for hecho in hechos:
        if not isinstance(hecho, dict):
            raise ErrorRespuesta()
        concepto, ref = hecho.get("concepto"), hecho.get("referencia")
        if not isinstance(concepto, str) or not isinstance(ref, str) or ref not in resultados:
            raise ErrorRespuesta()
        resultado = resultados[ref]
        if concepto in SIN_REGISTROS:
            if set(hecho) != {"concepto", "referencia"} or len(hechos) != 1 or resultado.nombre != "consultar_deudas":
                raise ErrorRespuesta()
            lineas.append(_renderizar_ausencia(concepto, resultado.datos))
            continue

        deuda_id = hecho.get("deuda_id")
        if set(hecho) != {"concepto", "deuda_id", "referencia"} or type(deuda_id) is not int:
            raise ErrorRespuesta()
        clave = (concepto, deuda_id, ref)
        if clave in vistos:
            raise ErrorRespuesta()
        vistos.add(clave)

        if concepto in CONCEPTOS_CONSULTA and resultado.nombre == "consultar_deudas":
            datos = next((deuda for deuda in resultado.datos["deudas"] if deuda["deuda_id"] == deuda_id), None)
            if datos is None:
                raise ErrorRespuesta()
            lineas.append(_renderizar_consulta(concepto, datos))
            if concepto != "vencimiento":
                montos.add(datos[concepto])
        elif concepto in CONCEPTOS_ESCRITURA and resultado.nombre == CONCEPTOS_ESCRITURA[concepto]:
            if deuda_id != resultado.datos["deuda_id"]:
                raise ErrorRespuesta()
            lineas.append(_renderizar_escritura(concepto, resultado.datos))
            montos.add(resultado.datos["monto"])
            if concepto == "link_pago":
                enlaces.add(resultado.datos["url"])
            confirmadas.add(ref)
        else:
            raise ErrorRespuesta()

    if confirmadas != escrituras:
        raise ErrorRespuesta()
    salida = "\n".join(lineas)
    bloqueo = detectar_bloqueo(salida, montos, enlaces)
    if bloqueo:
        raise ErrorRespuesta(bloqueo)
    return salida
