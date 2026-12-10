import json
import os
import re
from dataclasses import dataclass
from datetime import date, timedelta
from inspect import signature
from typing import Protocol

import anthropic

from .guardrails import leer_montos, normalizar
from .prompts import MENSAJE_DERIVADO, SISTEMA
from .tools import ESQUEMAS, ESTADOS_SIN_LINK, hoy_chile

MODELOS_CON_FALLBACK = {
    "claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5",
}


@dataclass
class TurnoLLM:
    stop_reason: str | None
    bloques: list[dict]


class LLM(Protocol):
    def completar(self, mensajes: list[dict]) -> TurnoLLM: ...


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
            max_tokens=16000,
            system=f"{SISTEMA}\n\nHoy es {hoy_chile().isoformat()} en Chile.",
            messages=mensajes,
            tools=ESQUEMAS,
            tool_choice={"type": "auto"},
            output_config={"effort": "low"},
            **self.opciones_beta,
        )
        motivo = respuesta.stop_reason
        if motivo not in {"tool_use", "end_turn", "stop_sequence"}:
            return TurnoLLM(motivo, [])
        bloques = []
        for bloque in respuesta.content:
            if bloque.type == "tool_use":
                bloques.append({
                    "type": "tool_use", "id": bloque.id, "name": bloque.name, "input": bloque.input,
                })
            elif bloque.type == "text":
                bloques.append({"type": "text", "text": bloque.text})
            elif hasattr(bloque, "model_dump"):
                bloques.append(bloque.model_dump(exclude_none=True))
        return TurnoLLM(motivo, bloques)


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
PROMESA = re.compile(r"\b(?:prometo|promesa|me comprometo|pagare|el dia)\b")
SALDO = re.compile(r"\b(?:saldo|cuanto debo|cuanto es mi deuda|cuota minima|deudas?)\b")
SALUDO = re.compile(r"\b(?:hola|gracias|buen(?:os|as)? (?:dias|tardes|noches)|inutil|idiota|basura)\b")
PEDIR_DEUDA = "Indique el acreedor o el producto de la deuda a la que se refiere."


def _pesos(monto: int) -> str:
    return "$" + f"{monto:,}".replace(",", ".")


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
            if SALUDO.search(texto):
                return _texto("Estoy disponible para ayudarle con consultas sobre su deuda o sus opciones de pago.")
            return _usar(mensajes, "derivar_a_humano", motivo="Solicitud fuera de las herramientas disponibles")

        resultado = contenido[0]
        if resultado["is_error"]:
            return _texto(resultado["content"])
        datos = json.loads(resultado["content"])
        if datos.get("derivada"):
            return _texto(MENSAJE_DERIVADO)
        if "url" in datos:
            return _texto(f"Puede pagar {_pesos(datos['monto'])} en {datos['url']}")
        if "fecha_compromiso" in datos:
            fecha = date.fromisoformat(datos["fecha_compromiso"]).strftime("%d-%m-%Y")
            return _texto(f"Registré su compromiso por {_pesos(datos['monto'])} para el {fecha}.")

        deudas = datos["deudas"]
        promesa = bool(PROMESA.search(texto))
        pago = bool(PAGO.search(texto)) and "cuanto debo" not in texto
        if not promesa and not pago:
            if not deudas:
                return _texto("No hay deudas registradas a su nombre.")
            if "cuota minima" in texto:
                cuotas = ", ".join(_pesos(deuda["cuota_minima"]) for deuda in deudas)
                return _texto(f"Las cuotas mínimas registradas son {cuotas}.")
            saldos = ", ".join(_pesos(deuda["saldo"]) for deuda in deudas)
            return _texto(f"Los saldos registrados son {saldos}.")

        if not promesa:
            deudas = [deuda for deuda in deudas if deuda["estado"] not in ESTADOS_SIN_LINK and deuda["saldo"] > 0]
        if not deudas:
            return _texto("No hay una deuda disponible para esta solicitud.")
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
            return _texto("Indique el monto en pesos enteros.")
        if len(montos) > 1:
            return _texto("Indique un único monto para esta solicitud.")
        monto = next(iter(montos), None)
        if TOTAL.search(texto) and monto is None:
            monto = deuda["saldo"]
        if promesa:
            fecha = _fecha_promesa(texto)
            if fecha is None or monto is None:
                return _texto("Indique el monto y la fecha del compromiso en formato año-mes-día.")
            return _usar(mensajes, "registrar_promesa", deuda_id=deuda["deuda_id"], monto=monto, fecha=fecha)

        if monto is None:
            monto = min(deuda["cuota_minima"], deuda["saldo"])
        return _usar(mensajes, "generar_link_pago", deuda_id=deuda["deuda_id"], monto=monto)


def obtener_llm() -> LLM:
    if os.getenv("ANTHROPIC_API_KEY", "").strip():
        return ClaudeLLM()
    return LLMGuionado()
