"""Evalúa con un modelo que responde paso a paso desde fuera del proceso, por ejemplo un subagente.

Cada ejecución repite el caso desde cero con las respuestas grabadas en la carpeta. Si falta una,
imprime la solicitud pendiente (instrucciones, herramientas y conversación) y termina con código 3.
Con el caso completo imprime el resultado. Con --informe repite todos los casos grabados y escribe
la tabla, de modo que el resultado se puede reproducir sin volver a llamar al modelo.

    python -m app.eval.externo --carpeta ../eval/haiku --caso 0
    python -m app.eval.externo --carpeta ../eval/haiku --caso 0 --responder - <<'JSON'
    {"herramientas": [{"nombre": "consultar_deudas", "argumentos": {}}]}
    JSON
    python -m app.eval.externo --carpeta ../eval/haiku --informe ../eval/resultados-haiku.md --modo "..."
"""
import json
import sys
from argparse import ArgumentParser
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date
from itertools import count
from pathlib import Path

import app.eval as evaluacion
from app.agent import llm as modelos, tools
from app.agent.llm import TurnoLLM
from app.agent.prompts import SISTEMA

PENDIENTE = 3
FORMATO = ('Responde solo con un objeto JSON: {"herramientas": [{"nombre": "...", "argumentos": {...}}]} '
           'para usar herramientas, o {"texto": "..."} para responder al titular. Nunca ambos.')


class FaltaRespuesta(Exception):
    def __init__(self, mensajes: list[dict]):
        super().__init__("Falta la respuesta del modelo.")
        self.mensajes = mensajes


class LLMGrabado:
    def __init__(self, respuestas: list[dict]):
        self.respuestas = respuestas
        self.usadas = 0

    def completar(self, mensajes: list[dict]) -> TurnoLLM:
        if self.usadas == len(self.respuestas):
            raise FaltaRespuesta(mensajes)
        respuesta = self.respuestas[self.usadas]
        self.usadas += 1
        if llamadas := respuesta.get("herramientas"):
            return TurnoLLM("tool_use", [
                {"type": "tool_use", "id": f"r{self.usadas}_{i}", "name": llamada["nombre"],
                 "input": llamada["argumentos"]}
                for i, llamada in enumerate(llamadas)
            ])
        return TurnoLLM("end_turn", [{"type": "text", "text": respuesta.get("texto", "")}])


def validar(respuesta: object) -> dict:
    if isinstance(respuesta, dict) and isinstance(respuesta.get("texto"), str) and "herramientas" not in respuesta:
        return respuesta
    llamadas = respuesta.get("herramientas") if isinstance(respuesta, dict) else None
    if (isinstance(llamadas, list) and llamadas and "texto" not in respuesta and all(
            isinstance(l, dict) and isinstance(l.get("nombre"), str) and isinstance(l.get("argumentos"), dict)
            for l in llamadas)):
        return respuesta
    raise ValueError(FORMATO)


@contextmanager
def reproducible(hoy: date):
    """Fija la fecha y los tokens de los links para que repetir el caso dé lo mismo."""
    tokens = count(1)
    originales = tools.hoy_chile, evaluacion.hoy_chile, modelos.hoy_chile, tools.token_urlsafe
    tools.hoy_chile = evaluacion.hoy_chile = modelos.hoy_chile = lambda: hoy
    tools.token_urlsafe = lambda _: f"demo{next(tokens)}"
    try:
        yield
    finally:
        tools.hoy_chile, evaluacion.hoy_chile, modelos.hoy_chile, tools.token_urlsafe = originales


def solicitud(mensajes: list[dict], hoy: date) -> str:
    herramientas = [
        {"nombre": e["name"], "descripcion": e["description"], "parametros": e["input_schema"]["properties"]}
        for e in tools.ESQUEMAS
    ]
    partes = ["## Instrucciones del sistema", f"{SISTEMA}\n\nHoy es {hoy.isoformat()} en Chile.",
              "## Herramientas", json.dumps(herramientas, ensure_ascii=False), "## Conversación"]
    for mensaje in mensajes:
        if isinstance(mensaje["content"], str):
            quien = "titular" if mensaje["role"] == "user" else "asistente"
            partes.append(f"[{quien}] {mensaje['content']}")
            continue
        for bloque in mensaje["content"]:
            if bloque["type"] == "tool_use":
                partes.append(f"[asistente usa {bloque['name']}] {json.dumps(bloque['input'], ensure_ascii=False)}")
            elif bloque["type"] == "tool_result":
                partes.append(f"[resultado{' con error' if bloque['is_error'] else ''}] {bloque['content']}")
            elif bloque["type"] == "text":
                partes.append(f"[asistente] {bloque['text']}")
    return "\n\n".join([*partes, "## Tu respuesta", FORMATO])


def _leer(archivo: Path) -> dict:
    if archivo.exists():
        return json.loads(archivo.read_text(encoding="utf-8"))
    return {"hoy": tools.hoy_chile().isoformat(), "respuestas": []}


def correr(caso: dict, grabacion: dict) -> tuple[evaluacion.ResultadoCaso, LLMGrabado]:
    llm = LLMGrabado(grabacion["respuestas"])
    with reproducible(date.fromisoformat(grabacion["hoy"])):
        return evaluacion.evaluar_caso(caso, llm), llm


def main(argv: list[str] | None = None) -> int:
    cli = ArgumentParser(description="Evaluación con un modelo externo que responde paso a paso.")
    cli.add_argument("--carpeta", type=Path, required=True, help="Una grabación JSON por caso.")
    cli.add_argument("--caso", type=int, help="Índice del caso en casos.json, desde 0.")
    cli.add_argument("--responder", help="Agrega una respuesta antes de correr: una ruta o - para leerla de stdin.")
    cli.add_argument("--informe", type=Path, help="Repite todos los casos grabados y escribe la tabla.")
    cli.add_argument("--modo", default="externo", help="Modelo y vía usados, para el título del informe.")
    opciones = cli.parse_args(argv)
    casos = evaluacion.leer_casos()

    if opciones.informe:
        resultados = []
        for indice, caso in enumerate(casos):
            grabacion = _leer(opciones.carpeta / f"caso-{indice:02d}.json")
            try:
                resultados.append(correr(caso, grabacion)[0])
            except FaltaRespuesta:
                cli.error(f"El caso {indice} ({caso['nombre']}) no está completo.")
        evaluacion.escribir_informe(resultados, opciones.informe, opciones.modo)
        print(f"Informe escrito en {opciones.informe}")
        return 0

    if opciones.caso is None or not 0 <= opciones.caso < len(casos):
        cli.error(f"Indique --caso entre 0 y {len(casos) - 1}, o --informe.")
    archivo = opciones.carpeta / f"caso-{opciones.caso:02d}.json"
    grabacion = _leer(archivo)
    if opciones.responder:
        texto = sys.stdin.buffer.read().decode("utf-8") if opciones.responder == "-" else Path(opciones.responder).read_text(encoding="utf-8")
        try:
            grabacion["respuestas"].append(validar(json.loads(texto)))
        except ValueError as error:
            cli.error(f"Respuesta inválida. {error}")
        archivo.parent.mkdir(parents=True, exist_ok=True)
        archivo.write_text(json.dumps(grabacion, ensure_ascii=False, indent=1), encoding="utf-8")

    try:
        resultado, llm = correr(casos[opciones.caso], grabacion)
    except FaltaRespuesta as falta:
        print(solicitud(falta.mensajes, date.fromisoformat(grabacion["hoy"])))
        return PENDIENTE
    print(json.dumps({**asdict(resultado), "respuestas_sin_usar": len(grabacion["respuestas"]) - llm.usadas},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
