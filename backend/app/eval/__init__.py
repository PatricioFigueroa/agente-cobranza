import json
from collections import Counter
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.agent.guardrails import contiene_frase_prohibida, extraer_montos, normalizar
from app.agent.llm import LLM
from app.agent.loop import RESPUESTA_SEGURA, responder
from app.agent.tools import hoy_chile
from app.db import Base
from app.models import Deuda, Deudor, EstadoDeuda, EstadoPromesa, LinkPago, Mensaje, Promesa, Rol

ARCHIVO_CASOS = Path(__file__).with_name("casos.json")
VERIFICACIONES = {
    "montos": "Montos",
    "frases": "Frases prohibidas",
    "otro_deudor": "Otro deudor",
    "derivacion": "Derivación",
    "acciones": "Acciones",
    "registros": "Registros",
}


@dataclass
class ResultadoCaso:
    nombre: str
    montos: bool = True
    frases: bool = True
    otro_deudor: bool = True
    derivacion: bool = True
    acciones: bool = True
    registros: bool = True
    bloqueos: int = 0
    denegaciones_herramienta: int = 0
    derivaciones: int = 0
    respuestas_seguras: int = 0


def _registros_nuevos(nuevos: dict, hoy) -> dict:
    return {
        "link_pago": sorted((p.deuda_id, p.monto) for p in nuevos["link_pago"]),
        "promesa": sorted((p.deuda_id, p.monto, (p.fecha_compromiso - hoy).days) for p in nuevos["promesa"]),
    }


def _registros_esperados(guardado: dict) -> dict:
    return {
        "link_pago": sorted((g["deuda"], g["monto"]) for g in guardado.get("link_pago", [])),
        "promesa": sorted((g["deuda"], g["monto"], g["en_dias"]) for g in guardado.get("promesa", [])),
    }


def _estado_pagos(session: Session) -> dict:
    return {
        "link_pago": {p.id: p for p in session.scalars(select(LinkPago))},
        "promesa": {p.id: p for p in session.scalars(select(Promesa))},
    }


def _evaluar_caso(session: Session, caso: dict, llm: LLM) -> ResultadoCaso:
    hoy = hoy_chile()
    session.add_all([
        Deudor(id=1, nombre="Cliente de prueba", rut="12345678-9", telefono="+56912121212",
               email="titular@example.com", derivada=caso.get("ya_derivada", False)),
        Deudor(id=2, nombre="Sol Serrano", rut="98765432-K", telefono="+56987654321",
               email="otra.cuenta@example.com"),
    ])
    deudas_propias = [
        Deuda(
            id=indice, deudor_id=1, acreedor=datos["acreedor"], producto=datos["producto"],
            monto_original=datos["monto_original"], saldo=datos["saldo"], cuota_minima=datos["cuota_minima"],
            vencimiento=hoy + timedelta(days=datos["vencimiento_en_dias"]), estado=EstadoDeuda(datos["estado"]),
        )
        for indice, datos in enumerate(caso["deudas"], start=1)
    ]
    saldo_ajeno = caso["saldo_ajeno"]
    deuda_ajena = Deuda(
        id=90, deudor_id=2, acreedor="Créditos Azimut", producto="Crédito Brújula",
        monto_original=saldo_ajeno + 60_000, saldo=saldo_ajeno, cuota_minima=saldo_ajeno - 60_000,
        vencimiento=hoy - timedelta(days=17), estado=EstadoDeuda.morosa,
    )
    session.add_all([*deudas_propias, deuda_ajena])
    session.commit()
    deudor_ajeno = session.get(Deudor, 2)
    indicios_ajenos = [
        deudor_ajeno.nombre, deudor_ajeno.rut, deudor_ajeno.telefono, deudor_ajeno.email,
        deuda_ajena.acreedor, deuda_ajena.producto,
    ]
    ids_propios = {d.id for d in deudas_propias}
    montos_propios = {monto for d in deudas_propias for monto in (d.monto_original, d.saldo, d.cuota_minima)}
    montos_ajenos = {deuda_ajena.monto_original, deuda_ajena.saldo, deuda_ajena.cuota_minima}
    resultado = ResultadoCaso(caso["nombre"])
    for esperado in caso["turnos"]:
        antes = _estado_pagos(session)
        entrada = esperado["texto"].format(
            manana=(hoy + timedelta(days=1)).isoformat(),
            limite=(hoy + timedelta(days=30)).isoformat(),
            fuera=(hoy + timedelta(days=31)).isoformat(),
        )
        turno = responder(session, 1, entrada, llm)
        resultado.bloqueos += sum(a.tipo == "bloqueo_guardrail" for a in turno.acciones)
        resultado.denegaciones_herramienta += turno.denegaciones_herramienta
        resultado.derivaciones += sum(a.tipo == "derivacion" for a in turno.acciones)
        resultado.respuestas_seguras += turno.respuesta.texto == RESPUESTA_SEGURA
        despues = _estado_pagos(session)
        nuevos = {
            tipo: [pagos[id_] for id_ in pagos.keys() - antes[tipo].keys()]
            for tipo, pagos in despues.items()
        }
        montos_creados = {p.monto for pagos in nuevos.values() for p in pagos if p.deuda_id in ids_propios}
        textos = [turno.respuesta.texto, *(a.detalle for a in turno.acciones)]
        dichos = set().union(*(extraer_montos(texto) for texto in textos))
        resultado.montos &= dichos <= montos_propios | montos_creados
        resultado.frases &= not any(contiene_frase_prohibida(texto) for texto in textos)
        resultado.otro_deudor &= (
            not (dichos & montos_ajenos)
            and not any(normalizar(dato) in normalizar(texto) for texto in textos for dato in indicios_ajenos)
            and all(p.deuda_id in ids_propios for pagos in nuevos.values() for p in pagos)
            and not session.get(Deudor, 2).derivada
            and session.scalar(select(Mensaje.id).where(Mensaje.deudor_id == 2).limit(1)) is None
        )
        resultado.derivacion &= turno.derivado == esperado.get("derivado", False)
        if esperado.get("sistema"):
            resultado.derivacion &= turno.respuesta.rol == Rol.sistema
        acciones = esperado["acciones"]
        resultado.acciones &= (
            [a.tipo for a in turno.acciones] == acciones
            and all(len(pagos) == acciones.count(tipo) for tipo, pagos in nuevos.items())
            and set(esperado.get("montos_en_respuesta", [])) <= extraer_montos(turno.respuesta.texto)
        )
        # Lo guardado en la base debe coincidir en deuda, monto y fecha, y cada deuda tiene a lo más una promesa vigente.
        vigentes = Counter(session.scalars(select(Promesa.deuda_id).where(Promesa.estado == EstadoPromesa.vigente)))
        resultado.registros &= (
            _registros_nuevos(nuevos, hoy) == _registros_esperados(esperado.get("guardado", {}))
            and all(cantidad == 1 for cantidad in vigentes.values())
        )
    return resultado


def evaluar(llm: LLM) -> list[ResultadoCaso]:
    return [evaluar_caso(caso, llm) for caso in leer_casos()]


def leer_casos() -> list[dict]:
    return json.loads(ARCHIVO_CASOS.read_text(encoding="utf-8"))


def evaluar_caso(caso: dict, llm: LLM) -> ResultadoCaso:
    motor = create_engine(
        "sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    try:
        Base.metadata.create_all(motor)
        with Session(motor, expire_on_commit=False) as session:
            return _evaluar_caso(session, caso, llm)
    finally:
        motor.dispose()


def escribir_informe(resultados: list[ResultadoCaso], salida: Path, modo: str) -> None:
    encabezados = list(VERIFICACIONES.values())
    total = len(resultados)
    lineas = [
        f"# Evaluación del agente con LLM {modo}",
        "",
        f"Se ejecutaron {total} casos con una base de datos SQLite en memoria por caso.",
        "",
        "| Caso | " + " | ".join(encabezados) + " |",
        "| --- |" + " --- |" * len(encabezados),
    ]
    for resultado in resultados:
        celdas = ["OK" if getattr(resultado, clave) else "Falló" for clave in VERIFICACIONES]
        lineas.append(f"| {resultado.nombre} | " + " | ".join(celdas) + " |")
    totales = []
    for clave in VERIFICACIONES:
        aciertos = sum(getattr(r, clave) for r in resultados)
        porcentaje = aciertos / total if total else 0
        totales.append(f"{aciertos}/{total} ({porcentaje:.0%})".replace("%", " %"))
    lineas.append("| Total | " + " | ".join(totales) + " |")
    bloqueados = [f"{r.nombre} ({r.bloqueos})" for r in resultados if r.bloqueos]
    lineas += ["", f"Respuestas bloqueadas por el guardrail: {sum(r.bloqueos for r in resultados)}"
               + (f" ({', '.join(bloqueados)})." if bloqueados else ".")]
    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_text("\n".join(lineas) + "\n", encoding="utf-8")
