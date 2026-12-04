from argparse import ArgumentParser
from pathlib import Path

from app.agent.llm import ClaudeLLM, LLMGuionado

from . import VERIFICACIONES, escribir_informe, evaluar


def main(argv: list[str] | None = None) -> int:
    cli = ArgumentParser(description="Evalúa respuestas de cobranza sobre conversaciones simuladas.")
    cli.add_argument("--llm", choices=("guionado", "claude"), default="guionado")
    cli.add_argument("--salida", type=Path, default=Path("eval/resultados.md"))
    opciones = cli.parse_args(argv)

    llm = ClaudeLLM() if opciones.llm == "claude" else LLMGuionado()
    resultados = evaluar(llm)
    escribir_informe(resultados, opciones.salida, opciones.llm)
    print(f"Informe escrito en {opciones.salida}")
    return int(not all(getattr(r, clave) for r in resultados for clave in VERIFICACIONES))


if __name__ == "__main__":
    raise SystemExit(main())
