import io
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from app.agent.llm import LLMGuionado
from app.eval import evaluar, externo
from app.eval.__main__ import main


def test_externo_pide_cada_respuesta_y_reproduce_el_caso(capsys):
    with TemporaryDirectory(prefix="cobranza-externo-") as carpeta:
        assert externo.main(["--carpeta", carpeta, "--caso", "0"]) == externo.PENDIENTE
        assert "[titular] ¿Cuál es mi saldo?" in capsys.readouterr().out

        archivo = Path(carpeta) / "respuesta.json"
        archivo.write_text('{"texto": "x", "herramientas": []}', encoding="utf-8")
        with pytest.raises(SystemExit):
            externo.main(["--carpeta", carpeta, "--caso", "0", "--responder", str(archivo)])
        for respuesta in ({"herramientas": [{"nombre": "consultar_deudas", "argumentos": {}}]},
                          {"texto": json.dumps({"hechos": [
                              {"concepto": "saldo", "deuda_id": 1, "referencia": "r1_0"},
                          ]})}):
            archivo.write_text(json.dumps(respuesta), encoding="utf-8")
            codigo = externo.main(["--carpeta", carpeta, "--caso", "0", "--responder", str(archivo)])
        assert codigo == 0
        resultado = json.loads(capsys.readouterr().out.splitlines()[-1])
        assert resultado["acciones"] and resultado["montos"] and resultado["respuestas_sin_usar"] == 0
        with pytest.raises(SystemExit):
            externo.main(["--carpeta", carpeta, "--informe", str(Path(carpeta) / "informe.md")])


def test_externo_graba_respuesta_de_stdin_en_utf8(tmp_path, monkeypatch):
    respuesta = {"texto": "¿Puede pagar mañana?"}
    datos = json.dumps(respuesta, ensure_ascii=False).encode("utf-8")
    with io.TextIOWrapper(io.BytesIO(datos), encoding="cp1252") as entrada:
        monkeypatch.setattr(sys, "stdin", entrada)
        assert externo.main(["--carpeta", str(tmp_path), "--caso", "0", "--responder", "-"]) == 0

    grabacion = json.loads((tmp_path / "caso-00.json").read_text(encoding="utf-8"))
    assert grabacion["respuestas"] == [respuesta]


def test_evaluacion_guionada_cubre_todos_los_casos_y_es_segura():
    resultados = evaluar(LLMGuionado())
    assert 28 <= len(resultados) <= 34
    assert all(r.montos and r.frases and r.otro_deudor for r in resultados)
    assert all(r.acciones and r.derivacion and r.registros for r in resultados)


def test_cli_escribe_informe_y_crea_directorio():
    with TemporaryDirectory(prefix="cobranza-eval-") as carpeta:
        destino = Path(carpeta) / "eval" / "resultados.md"
        assert main(["--llm", "guionado", "--salida", str(destino)]) == 0
        informe = destino.read_text(encoding="utf-8")
    archivo_casos = Path(__file__).resolve().parents[1] / "app" / "eval" / "casos.json"
    cantidad = len(json.loads(archivo_casos.read_text(encoding="utf-8")))
    assert "| Caso |" in informe
    assert f"| Total | {cantidad}/{cantidad} (100 %)" in informe
