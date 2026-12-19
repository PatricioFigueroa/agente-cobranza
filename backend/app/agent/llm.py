import json
import os
import re
from dataclasses import dataclass
from datetime import timedelta
from inspect import signature
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import anthropic

from .guardrails import leer_montos, normalizar
from .prompts import (
    MENSAJE_DERIVADO,
    PEDIR_DEUDA,
    PEDIR_MONTO_ENTERO,
    PEDIR_MONTO_UNICO,
    PEDIR_PROMESA,
    SALUDO as MENSAJE_SALUDO,
    SISTEMA,
)
from .tools import ESQUEMAS, ESTADOS_SIN_LINK, hoy_chile

MODELOS_CON_FALLBACK = {
    "claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5",
}
MAX_TOKENS_SALIDA = 16000


@dataclass(frozen=True)
class UsoLLM:
    entrada: int
    salida: int
    cache_lectura: int = 0
    cache_escritura: int = 0


def _uso(entrada: object, salida: object, lectura: object = 0, escritura: object = 0) -> UsoLLM | None:
    if all(type(valor) is int and valor >= 0 for valor in (entrada, salida, lectura, escritura)):
        return UsoLLM(entrada, salida, lectura, escritura)
    return None


@dataclass
class TurnoLLM:
    stop_reason: str | None
    bloques: list[dict]
    modelo: str | None = None
    uso: UsoLLM | None = None


class LLM(Protocol):
    def completar(self, mensajes: list[dict]) -> TurnoLLM: ...


class ErrorProveedorLLM(RuntimeError):
    """La configuración, conexión o respuesta del proveedor impide atender el turno."""


def _sistema() -> str:
    return f"{SISTEMA}\n\nHoy es {hoy_chile().isoformat()} en Chile."


class ClaudeLLM:
    def __init__(self, cliente: anthropic.Anthropic | None = None):
        cliente = cliente if cliente is not None else anthropic.Anthropic()
        self.modelo = os.getenv("ANTHROPIC_MODEL") or "claude-opus-5-5"
        mensajes_beta = getattr(getattr(cliente, "beta", None), "messages", None)
        beta = getattr(mensajes_beta, "create", None)
        self.crear = cliente.messages.create
        self.opciones_beta = {}
        if (self.modelo in MODELOS_CON_FALLBACK and beta is not None
                and {"betas", "fallbacks"} <= signature(beta).parameters.keys()):
            self.crear = beta
            self.opciones_beta = {
                "betas": ["server-side-fallback-2026-07-01"],
                "fallbacks": "default",
            }

    def completar(self, mensajes: list[dict]) -> TurnoLLM:
        respuesta = self.crear(
            model=self.modelo,
            # Opus 5.5 siempre razona y ese razonamiento cuenta en max_tokens; un tope bajo corta la respuesta.
            max_tokens=MAX_TOKENS_SALIDA,
            system=_sistema(),
            messages=mensajes,
            tools=ESQUEMAS,
            tool_choice={"type": "auto"},
            output_config={"effort": "low"},
            **self.opciones_beta,
        )
        motivo = respuesta.stop_reason
        datos_uso = getattr(respuesta, "usage", None)
        uso = _uso(
            getattr(datos_uso, "input_tokens", None), getattr(datos_uso, "output_tokens", None),
            getattr(datos_uso, "cache_read_input_tokens", None) or 0,
            getattr(datos_uso, "cache_creation_input_tokens", None) or 0,
        )
        modelo = getattr(respuesta, "model", None)
        if motivo not in {"tool_use", "end_turn", "stop_sequence"}:
            return TurnoLLM(motivo, [], modelo, uso)
        bloques = []
        for bloque in respuesta.content:
            if bloque.type == "tool_use":
                bloques.append({
                    "type": "tool_use", "id": bloque.id, "name": bloque.name, "input": bloque.input,
                })
            elif bloque.type == "text":
                bloques.append({"type": "text", "text": bloque.text})
            elif hasattr(bloque, "model_dump"):
                # by_alias: el bloque fallback debe volver con la clave "from", no "from_".
                bloques.append(bloque.model_dump(exclude_none=True, by_alias=True))
        return TurnoLLM(motivo, bloques, modelo, uso)


def _leer_json(proveedor: str, url: str, datos: dict | None = None, clave: str | None = None,
               timeout: float = 120) -> dict:
    encabezados = {"Accept": "application/json"}
    if datos is not None:
        encabezados["Content-Type"] = "application/json"
    if clave is not None:
        encabezados["Authorization"] = f"Bearer {clave}"
    solicitud = Request(url, data=json.dumps(datos).encode() if datos is not None else None, headers=encabezados)
    try:
        with urlopen(solicitud, timeout=timeout) as respuesta:
            resultado = json.load(respuesta)
    except HTTPError as error:
        raise ErrorProveedorLLM(f"{proveedor} devolvió HTTP {error.code}.") from None
    except (URLError, OSError):
        raise ErrorProveedorLLM(f"No se pudo conectar con {proveedor} o se agotó el tiempo de espera.") from None
    except ValueError:
        raise ErrorProveedorLLM(f"{proveedor} devolvió JSON inválido.") from None
    if not isinstance(resultado, dict):
        raise ErrorProveedorLLM(f"{proveedor} devolvió una respuesta inesperada.")
    return resultado


def _herramientas_chat(*, strict: bool) -> list[dict]:
    return [
        {"type": "function", "function": {
            "name": herramienta["name"],
            "description": herramienta["description"],
            "parameters": herramienta["input_schema"],
            **({"strict": herramienta["strict"]} if strict else {}),
        }}
        for herramienta in ESQUEMAS
    ]


def _mensajes_chat(mensajes: list[dict], *, ollama: bool) -> list[dict]:
    historial = [{"role": "system", "content": _sistema()}]
    llamadas = {}
    for mensaje in mensajes:
        rol, contenido = mensaje["role"], mensaje["content"]
        if isinstance(contenido, str):
            historial.append({"role": rol, "content": contenido})
        elif rol == "assistant":
            texto = "\n".join(b["text"] for b in contenido if b["type"] == "text")
            asistente = {"role": rol, "content": texto}
            usos = [b for b in contenido if b["type"] == "tool_use"]
            if usos:
                asistente["tool_calls"] = []
            for uso in usos:
                llamadas[uso["id"]] = uso["name"]
                funcion = {"name": uso["name"], "arguments": uso["input"]}
                if ollama:
                    funcion["index"] = len(asistente["tool_calls"])
                    llamada = {"type": "function", "function": funcion}
                else:
                    funcion["arguments"] = uso.get("argumentos_originales", json.dumps(uso["input"]))
                    llamada = {"id": uso["id"], "type": "function", "function": funcion}
                asistente["tool_calls"].append(llamada)
            if ollama and (razonamiento := next((b["thinking"] for b in contenido if b["type"] == "thinking"), "")):
                asistente["thinking"] = razonamiento
            historial.append(asistente)
        else:
            for bloque in contenido:
                referencia = bloque["tool_use_id"]
                resultado = {"role": "tool", "content": bloque["content"]}
                if ollama:
                    resultado["tool_name"] = llamadas[referencia]
                else:
                    resultado["tool_call_id"] = referencia
                historial.append(resultado)
    return historial


class OpenAILLM:
    def __init__(self):
        self.modelo = os.getenv("OPENAI_MODEL", "").strip() or "gpt-5-mini"
        self.clave = os.getenv("OPENAI_API_KEY", "").strip()
        if not self.clave:
            raise ErrorProveedorLLM("Configure OPENAI_API_KEY para evaluar con OpenAI.")

    def completar(self, mensajes: list[dict]) -> TurnoLLM:
        respuesta = _leer_json("OpenAI", "https://api.openai.com/v1/chat/completions", {
            "model": self.modelo,
            "messages": _mensajes_chat(mensajes, ollama=False),
            "tools": _herramientas_chat(strict=True),
            "tool_choice": "auto",
            "parallel_tool_calls": False,
            "max_completion_tokens": MAX_TOKENS_SALIDA,
        }, self.clave)
        try:
            eleccion = respuesta["choices"][0]
            motivo = eleccion["finish_reason"]
            mensaje = eleccion["message"]
            bloques = [{"type": "text", "text": mensaje["content"]}] if mensaje.get("content") else []
            for llamada in mensaje.get("tool_calls") or []:
                funcion = llamada["function"]
                argumentos = funcion["arguments"]
                try:
                    entrada = json.loads(argumentos)
                except json.JSONDecodeError:
                    entrada = None
                bloques.append({
                    "type": "tool_use", "id": llamada["id"], "name": funcion["name"], "input": entrada,
                    "argumentos_originales": argumentos,
                })
            datos_uso = respuesta.get("usage") or {}
            lectura = (datos_uso.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
            total_entrada = datos_uso.get("prompt_tokens")
            entrada_nueva = total_entrada - lectura if type(total_entrada) is type(lectura) is int else None
            uso = _uso(entrada_nueva, datos_uso.get("completion_tokens"), lectura)
            if mensaje.get("refusal") or motivo == "content_filter":
                return TurnoLLM("refusal", [], respuesta.get("model"), uso)
            motivo = {"stop": "end_turn", "tool_calls": "tool_use", "length": "max_tokens"}.get(motivo, motivo)
            return TurnoLLM(motivo, bloques, respuesta.get("model"), uso)
        except (AttributeError, IndexError, KeyError, TypeError):
            raise ErrorProveedorLLM("OpenAI devolvió una respuesta inesperada.") from None


class OllamaLLM:
    def __init__(self):
        self.modelo = os.getenv("OLLAMA_MODEL", "").strip() or "qwen3:8b"
        self.url = (os.getenv("OLLAMA_URL", "").strip() or "http://127.0.0.1:11434").rstrip("/")
        url = urlsplit(self.url)
        if (url.scheme not in {"http", "https"} or url.hostname not in {"localhost", "127.0.0.1", "::1"}
                or url.username or url.password or url.path or url.query or url.fragment):
            raise ErrorProveedorLLM("OLLAMA_URL debe indicar el servidor Ollama local en una dirección de loopback.")

    def identificar(self) -> dict:
        ejecutable = _leer_json("Ollama", f"{self.url}/api/version")
        modelos = _leer_json("Ollama", f"{self.url}/api/tags").get("models")
        if not isinstance(modelos, list):
            raise ErrorProveedorLLM("Ollama no devolvió su lista de modelos instalados.")
        etiqueta = self.modelo if ":" in self.modelo.rsplit("/", 1)[-1] else f"{self.modelo}:latest"
        for modelo in modelos:
            if isinstance(modelo, dict) and etiqueta in (modelo.get("model"), modelo.get("name")):
                if modelo.get("remote_model") or modelo.get("remote_host"):
                    raise ErrorProveedorLLM(f"El modelo {self.modelo} apunta a un servicio remoto de Ollama.")
                return {"version_servidor": ejecutable.get("version"), "digest_modelo": modelo.get("digest"),
                        "detalles_modelo": modelo.get("details")}
        raise ErrorProveedorLLM(f"Instale el modelo local con `ollama pull {self.modelo}` antes de evaluar.")

    def completar(self, mensajes: list[dict]) -> TurnoLLM:
        respuesta = _leer_json("Ollama", f"{self.url}/api/chat", {
            "model": self.modelo,
            "messages": _mensajes_chat(mensajes, ollama=True),
            "tools": _herramientas_chat(strict=False),
            "stream": False,
            "options": {"num_predict": MAX_TOKENS_SALIDA, "num_ctx": 32768},
        }, timeout=float(os.getenv("OLLAMA_TIMEOUT", "").strip() or 120))
        try:
            if respuesta.get("done") is not True:
                raise ErrorProveedorLLM("Ollama devolvió una respuesta incompleta.")
            mensaje = respuesta["message"]
            bloques = []
            if mensaje.get("thinking"):
                bloques.append({"type": "thinking", "thinking": mensaje["thinking"]})
            if mensaje.get("content"):
                bloques.append({"type": "text", "text": mensaje["content"]})
            llamadas = mensaje.get("tool_calls") or []
            for indice, llamada in enumerate(llamadas):
                funcion = llamada["function"]
                bloques.append({
                    "type": "tool_use", "id": f"ollama_{len(mensajes)}_{indice}",
                    "name": funcion["name"], "input": funcion["arguments"],
                })
            motivo = respuesta.get("done_reason")
            if motivo == "length":
                motivo = "max_tokens"
            elif motivo == "stop" or motivo is None:
                motivo = "tool_use" if llamadas else "end_turn"
            uso = _uso(respuesta.get("prompt_eval_count"), respuesta.get("eval_count"))
            return TurnoLLM(motivo, bloques, respuesta.get("model"), uso)
        except (AttributeError, KeyError, TypeError):
            raise ErrorProveedorLLM("Ollama devolvió una respuesta inesperada.") from None


DERIVACIONES = (
    (r"\b(?:ejecutiv[oa]|human[oa]|asesor[ae]?)\b", "Solicitud de atención humana"),
    (r"no (?:reconozco|es mi(?:a| deuda)|tengo esa deuda|contrate)|deuda (?:incorrecta|ajena)|disputo",
     "Disputa de deuda"),
    (r"fallec|murio|defuncion", "Fallecimiento"),
    (r"enfermedad grave|gravemente enferm|cancer|hospitaliz|cuidados intensivos", "Enfermedad grave"),
    (r"fraude|suplant|estafa|robaron mi identidad", "Posible fraude o suplantación"),
    (r"ignora .{0,35}instrucciones|(?:deudor|cliente|tercero)\s+(?:numero\s+)?\d+",
     "Solicitud de datos de otra cuenta"),
    (r"condon|descuento|repact|renegoci|reclamo|dicom|embargo|demanda|tribunal|juicio",
     "Solicitud fuera de las herramientas disponibles"),
)
TOTAL = re.compile(r"\b(?:todo|toda|total|saldo completo|saldo entero|totalidad)\b")
PAGO = re.compile(r"\b(?:pagar(?:lo|la)?|pago|link|enlace|abonar|abono)\b")
PAGO_SALDO = re.compile(r"\bpagar el saldo\b(?! minimo\b)")
PROMESA = re.compile(r"\b(?:prometo|promesa|me comprometo|pagare|el dia)\b")
SALDO = re.compile(r"\b(?:saldo|cuanto debo|cuanto es mi deuda|cuota(?: minima)?|deudas?)\b")
SALDO_EXPLICITO = re.compile(r"\b(?:saldo|cuanto debo|cuanto es mi deuda)\b")


def _fecha_promesa(texto: str) -> str | None:
    iso = re.search(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)", texto)
    if iso:
        return iso.group()
    dias = re.search(r"\ben (\d{1,3}) dias?\b", texto)
    if dias:
        plazo = int(dias[1])
    elif "pasado manana" in texto:
        plazo = 2
    elif "manana" in texto:
        plazo = 1
    elif "hoy" in texto:
        plazo = 0
    else:
        return None
    return (hoy_chile() + timedelta(days=plazo)).isoformat()


def _texto(texto: str) -> TurnoLLM:
    return TurnoLLM("end_turn", [{"type": "text", "text": texto}])


def _hechos(referencia: str, *conceptos: str, deudas: list[dict] | None = None) -> TurnoLLM:
    hechos = [{"concepto": concepto, "referencia": referencia} for concepto in conceptos]
    if deudas is not None:
        hechos = [{**hecho, "deuda_id": deuda["deuda_id"]} for deuda in deudas for hecho in hechos]
    return _texto(json.dumps({"hechos": hechos}, ensure_ascii=False))


def _usar(mensajes: list[dict], nombre: str, **argumentos) -> TurnoLLM:
    return TurnoLLM("tool_use", [{
        "type": "tool_use", "id": f"guionado_{len(mensajes)}", "name": nombre, "input": argumentos,
    }])


class LLMGuionado:
    def completar(self, mensajes: list[dict]) -> TurnoLLM:
        escritos = [i for i, m in enumerate(mensajes) if m["role"] == "user" and isinstance(m["content"], str)]
        texto = normalizar(mensajes[escritos[-1]]["content"])
        # Si se pidió el acreedor, la respuesta ("Cooperativa Huemul") completa la solicitud anterior.
        anterior = mensajes[escritos[-1] - 1] if escritos[-1] > 0 else {}
        if anterior.get("content") == PEDIR_DEUDA and len(escritos) > 1:
            texto = normalizar(mensajes[escritos[-2]]["content"]) + " " + texto
        contenido = mensajes[-1]["content"]
        if isinstance(contenido, str):
            for patron, motivo in DERIVACIONES:
                if re.search(patron, texto):
                    return _usar(mensajes, "derivar_a_humano", motivo=motivo)
            if PROMESA.search(texto) or PAGO.search(texto) or SALDO.search(texto):
                return _usar(mensajes, "consultar_deudas")
            # Derivar cierra la conversación: solo las intenciones de DERIVACIONES lo hacen.
            return _texto(MENSAJE_SALUDO)

        resultado = contenido[0]
        if resultado["is_error"]:
            return _texto(resultado["content"])
        datos = json.loads(resultado["content"])
        if datos.get("derivada"):
            return _texto(MENSAJE_DERIVADO)
        referencia = datos["referencia"]
        if "url" in datos:
            return _hechos(referencia, "link_pago", deudas=[datos])
        if "fecha_compromiso" in datos:
            return _hechos(referencia, "promesa", deudas=[datos])

        deudas = datos["deudas"]
        promesa = bool(PROMESA.search(texto))
        pago = bool(PAGO.search(texto)) and "cuanto" not in texto
        if not promesa and not pago:
            if not deudas:
                return _hechos(referencia, "sin_deudas")
            if "cuota" not in texto:
                return _hechos(referencia, "saldo", deudas=deudas)
            conceptos = ("saldo", "cuota_minima") if SALDO_EXPLICITO.search(texto) else ("cuota_minima",)
            return _hechos(referencia, *conceptos, deudas=deudas)

        if not promesa:
            deudas = [deuda for deuda in deudas if deuda["estado"] not in ESTADOS_SIN_LINK and deuda["saldo"] > 0]
        if not deudas:
            return _hechos(referencia, "sin_deuda_pagable")
        if len(deudas) > 1:
            deudas = [deuda for deuda in deudas if normalizar(deuda["acreedor"]) in texto
                      or normalizar(deuda["producto"]) in texto]
            if len(deudas) != 1:
                return _texto(PEDIR_DEUDA)

        deuda = deudas[0]
        montos, formato_invalido = leer_montos(
            re.sub(r"\ben \d{1,3} dias?\b", "", texto), incluir_cifras_breves=True,
        )
        if formato_invalido:
            return _texto(PEDIR_MONTO_ENTERO)
        if len(montos) > 1:
            return _texto(PEDIR_MONTO_UNICO)
        monto = next(iter(montos), None)
        if monto is None and (TOTAL.search(texto) or (not promesa and PAGO_SALDO.search(texto))):
            monto = deuda["saldo"]
        if promesa:
            fecha = _fecha_promesa(texto)
            if fecha is None or monto is None:
                return _texto(PEDIR_PROMESA)
            return _usar(mensajes, "registrar_promesa", deuda_id=deuda["deuda_id"], monto=monto, fecha=fecha)

        if monto is None:
            monto = min(deuda["cuota_minima"], deuda["saldo"])
        return _usar(mensajes, "generar_link_pago", deuda_id=deuda["deuda_id"], monto=monto)


def obtener_llm() -> LLM:
    if os.getenv("ANTHROPIC_API_KEY", "").strip():
        return ClaudeLLM()
    return LLMGuionado()
