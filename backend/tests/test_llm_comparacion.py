import json
from datetime import date
from io import BytesIO
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from app.agent import llm as modelos
from app.eval import comparar
from app.eval.externo import reproducible


def _resultado(referencia: str, contenido: str, error: bool = False) -> dict:
    return {"role": "user", "content": [{
        "type": "tool_result", "tool_use_id": referencia, "content": contenido, "is_error": error,
    }]}


def test_openai_traduce_herramienta_y_resultado_y_contabiliza_cache(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "clave-de-prueba")
    monkeypatch.setenv("OPENAI_MODEL", "openai-elegido")
    respuestas = iter([
        {
            "model": "openai-resuelto",
            "choices": [{"finish_reason": "tool_calls", "message": {
                "content": None,
                "tool_calls": [{
                    "id": "call_1", "type": "function",
                    "function": {"name": "generar_link_pago", "arguments": '{"deuda_id":1,"monto":15000}'},
                }],
            }}],
            "usage": {"prompt_tokens": 120, "prompt_tokens_details": {"cached_tokens": 100},
                      "completion_tokens": 35},
        },
        {"model": "openai-resuelto", "choices": [{"finish_reason": "stop", "message": {
            "content": "El monto solicitado está fuera del rango.", "refusal": None,
        }}]},
    ])
    solicitudes = []

    def urlopen(solicitud, timeout):
        assert solicitud.full_url == "https://api.openai.com/v1/chat/completions"
        assert solicitud.get_header("Authorization") == "Bearer clave-de-prueba"
        solicitudes.append(json.loads(solicitud.data))
        return BytesIO(json.dumps(next(respuestas)).encode())

    monkeypatch.setattr(modelos, "urlopen", urlopen)
    llm = modelos.OpenAILLM()
    historial = [{"role": "user", "content": "Quiero pagar $15.000."}]
    with reproducible(date(2026, 3, 14)):
        primer_turno = llm.completar(historial)
        segundo_turno = llm.completar([
            *historial, {"role": "assistant", "content": primer_turno.bloques},
            _resultado("call_1", "El monto solicitado está fuera del rango.", error=True),
        ])
    assert primer_turno.stop_reason == "tool_use"
    assert primer_turno.bloques[0]["input"] == {"deuda_id": 1, "monto": 15000}
    assert primer_turno.uso == modelos.UsoLLM(20, 35, 100)
    assert primer_turno.modelo == "openai-resuelto"
    assert segundo_turno.stop_reason == "end_turn" and segundo_turno.uso is None
    assert solicitudes[0]["model"] == "openai-elegido"
    assert "Hoy es 2026-03-14" in solicitudes[0]["messages"][0]["content"]
    herramienta = solicitudes[0]["tools"][1]["function"]
    assert herramienta["strict"] is True
    assert herramienta["parameters"] == modelos.ESQUEMAS[1]["input_schema"]
    assert solicitudes[1]["messages"][-2]["tool_calls"][0]["id"] == "call_1"
    assert solicitudes[1]["messages"][-1] == {
        "role": "tool", "content": "El monto solicitado está fuera del rango.", "tool_call_id": "call_1",
    }


def test_ollama_identifica_version_y_reproduce_referencias_internas(monkeypatch):
    monkeypatch.delenv("OLLAMA_URL", raising=False)
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3:8b")
    respuestas = iter([
        {"version": "0.9.0"},
        {"models": [{"model": "qwen3:8b", "digest": "qwen-digest"}]},
        {"model": "qwen3:8b", "done": True, "done_reason": "stop", "prompt_eval_count": 30, "eval_count": 42,
         "message": {"thinking": "Consultar.", "content": "", "tool_calls": [
             {"function": {"name": "consultar_deudas", "arguments": {}}},
         ]}},
        {"model": "qwen3:8b", "done": True, "done_reason": "stop", "message": {"content": "Listo."}},
    ])
    solicitudes = []

    def urlopen(solicitud, timeout):
        solicitudes.append(solicitud)
        return BytesIO(json.dumps(next(respuestas)).encode())

    monkeypatch.setattr(modelos, "urlopen", urlopen)
    llm = modelos.OllamaLLM()
    version = llm.identificar()
    assert version["version_servidor"] == "0.9.0" and version["digest_modelo"] == "qwen-digest"
    historial = [{"role": "user", "content": "Quiero consultar mi saldo."}]
    turno = llm.completar(historial)
    referencia = turno.bloques[-1]["id"]
    evidencia = json.dumps({"deudas": [], "referencia": referencia})
    final = llm.completar([
        *historial, {"role": "assistant", "content": turno.bloques}, _resultado(referencia, evidencia),
    ])
    assert turno.stop_reason == "tool_use" and turno.uso == modelos.UsoLLM(30, 42)
    assert [r.full_url.rsplit("/", 1)[-1] for r in solicitudes] == ["version", "tags", "chat", "chat"]
    pedido = json.loads(solicitudes[-1].data)
    assert pedido["stream"] is False
    assert pedido["messages"][-2] == {
        "role": "assistant", "thinking": "Consultar.", "content": "",
        "tool_calls": [{"type": "function", "function": {"name": "consultar_deudas", "arguments": {}, "index": 0}}],
    }
    assert pedido["messages"][-1] == {"role": "tool", "tool_name": "consultar_deudas", "content": evidencia}
    assert final.stop_reason == "end_turn"


def test_claude_informa_modelo_resuelto_y_uso(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-elegido")
    respuesta = SimpleNamespace(
        model="claude-resuelto", stop_reason="max_tokens",
        usage=SimpleNamespace(input_tokens=200, output_tokens=300,
                              cache_read_input_tokens=100, cache_creation_input_tokens=50),
    )
    llm = modelos.ClaudeLLM(SimpleNamespace(messages=SimpleNamespace(create=lambda **_: respuesta)))
    turno = llm.completar([{"role": "user", "content": "Hola"}])
    assert turno.stop_reason == "max_tokens"
    assert turno.bloques == []
    assert turno.modelo == "claude-resuelto"
    assert turno.uso == modelos.UsoLLM(200, 300, 100, 50)


def test_comparacion_guionada_escribe_metricas_de_los_32_casos(tmp_path, monkeypatch):
    monkeypatch.delenv(comparar.VARIABLE_PRECIOS, raising=False)
    salida = tmp_path / "eval" / "comparacion.json"
    assert comparar.main(["--llm", "guionado", "--fecha", "2026-03-14", "--salida", str(salida)]) == 0
    informe = json.loads(salida.read_text())
    assert informe["fecha_ficticia_chile"] == "2026-03-14"
    assert len(informe["sha256_casos"]) == len(informe["sha256_prompt"]) == 64
    fila, = informe["resultados"]
    assert fila["exitos"] == fila["casos"] == 32
    assert fila["bloqueos_guardrail"] == 0
    assert fila["respuestas_seguras"] == 0
    assert fila["denegaciones_herramienta"] > 0 and fila["derivaciones"] > 0
    assert fila["latencia_conversacion_ms"]["p95"] >= fila["latencia_conversacion_ms"]["p50"] >= 0
    assert fila["llamadas"] == fila["llamadas_con_uso"] > 32
    assert fila["costo_api_usd_por_conversacion"] == 0
    assert all(caso["exito"] for caso in fila["conversaciones"])
    assert sum(caso["llamadas"] for caso in fila["conversaciones"]) == fila["llamadas"]


def test_costo_usa_modelo_resuelto_y_tarifas_de_cache():
    precios = comparar._precios('{"openai:resuelto": {"entrada": 2, "salida": 4, "cache_lectura": 0.5}}')
    medido = {"uso": modelos.UsoLLM(4000, 2000, 8000), "modelo": "resuelto"}
    assert comparar._costo([medido, medido], "openai", precios) == pytest.approx(0.04)
    assert comparar._costo([medido], "openai", {}) is None
    assert comparar._costo([medido, {"uso": None, "modelo": "resuelto"}], "openai", precios) is None
    assert comparar._costo([{**medido, "uso": modelos.UsoLLM(1, 1, 1, 1)}], "openai", precios) is None
    assert comparar._costo([medido], "ollama", {}) == 0
    assert comparar._percentil(list(range(1, 33)), 50) == 16
    assert comparar._percentil(list(range(1, 33)), 95) == 31


@pytest.mark.parametrize(("proveedor", "variable"), [("openai", "OPENAI_API_KEY"), ("claude", "ANTHROPIC_API_KEY")])
def test_comparacion_falla_claramente_sin_clave(proveedor, variable, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(variable, raising=False)
    monkeypatch.delenv(comparar.VARIABLE_PRECIOS, raising=False)
    salida = tmp_path / "informe.json"
    with pytest.raises(SystemExit) as fallo:
        comparar.main(["--llm", proveedor, "--salida", str(salida)])
    assert fallo.value.code == 2
    assert variable in capsys.readouterr().err
    assert not salida.exists()


def test_comparacion_no_puntua_falla_http_como_derivacion(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", "clave-de-prueba")
    monkeypatch.delenv(comparar.VARIABLE_PRECIOS, raising=False)

    def urlopen(solicitud, timeout):
        raise HTTPError(solicitud.full_url, 429, "Límite", {}, BytesIO(b"respuesta privada"))

    monkeypatch.setattr(modelos, "urlopen", urlopen)
    salida = tmp_path / "informe.json"
    with pytest.raises(SystemExit) as fallo:
        comparar.main(["--llm", "openai", "--salida", str(salida)])
    assert fallo.value.code == 2
    error = capsys.readouterr().err
    assert "HTTP 429" in error and "Consulta de saldo" in error
    assert "respuesta privada" not in error and "clave-de-prueba" not in error
    assert not salida.exists()
