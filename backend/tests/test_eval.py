import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.agent.llm import LLMGuionado
from app.eval import evaluar
from app.eval.__main__ import main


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
