# Comparación de modelos

La comparación ejecuta las mismas 32 conversaciones ficticias con cada proveedor seleccionado. Todos pasan por el mismo bucle de herramientas, las mismas reglas de autorización y el mismo renderizado del servidor. Cada conversación empieza con SQLite en memoria. El informe incluye la fecha simulada en Chile y las huellas SHA‑256 de los casos y del prompt para identificar qué se comparó.

## Ejecutar

Desde `backend/`, con las dependencias del proyecto instaladas, este comando funciona sin claves ni red.

```sh
uv run --no-sync python -m app.eval.comparar --llm guionado --salida /tmp/comparacion.json
```

Repita `--llm` para medir varios proveedores en el mismo informe. Fije `--fecha` si quiere reproducir la misma fecha simulada en otra ejecución.

```sh
uv run --no-sync python -m app.eval.comparar \
  --llm guionado --llm claude --llm openai --llm ollama \
  --fecha 2026-03-14 --salida /tmp/comparacion.json
```

| Opción | Configuración |
| --- | --- |
| `guionado` | Sin claves. Ejecuta las reglas locales con las herramientas reales del proyecto. |
| `claude` | `ANTHROPIC_API_KEY` y, opcionalmente, `ANTHROPIC_MODEL`. Usa el adaptador Claude del proyecto con un máximo de 120 segundos por solicitud. |
| `openai` | `OPENAI_API_KEY` y, opcionalmente, `OPENAI_MODEL` (por defecto `gpt-5-mini`). Usa Chat Completions con herramientas de función. |
| `ollama` | Un servidor en ejecución y un modelo con soporte de herramientas. Instale el modelo predeterminado con `ollama pull qwen3:8b`. Puede configurar `OLLAMA_MODEL`, `OLLAMA_URL` (por defecto `http://127.0.0.1:11434`, limitado a direcciones de loopback) y `OLLAMA_TIMEOUT` (segundos por llamada, por defecto 120; súbalo en equipos lentos). |

Las opciones `claude` y `openai` hacen llamadas a servicios de pago. La comparación de modelos reales es optativa. Quedan pendientes las mediciones con las APIs reales. Hay una corrida con un Qwen local en [eval/comparacion-qwen35-4b.json](../eval/comparacion-qwen35-4b.json): Qwen3.5-4B Q5_K_M en Ollama 0.40.19, parser y renderer `qwen3.5`, `OLLAMA_TIMEOUT=600`, GTX 1650 de 4 GB. La ejecución guionada y las pruebas con proveedores simulados sirven para comprobar el funcionamiento del banco de pruebas.

El código de salida es `0` si todos los casos pasan o `1` si se escribe un informe con fallos de calidad. Una clave ausente, un modelo local ausente o una falla de transporte detienen la ejecución con código `2` antes de escribir el informe. Si ya había un archivo en la ruta elegida, conserve la fecha de ejecución del informe para distinguirlo de una ejecución reciente.

## Leer el informe

| Campo | Medición |
| --- | --- |
| `exitos`, `aciertos_por_verificacion` | Un caso cuenta como éxito si pasa los criterios de montos, frases prohibidas, aislamiento entre titulares, derivación, acciones y registros, y completa todos sus turnos sin recurrir a una respuesta segura de contingencia ni sufrir un rechazo del modelo. |
| `bloqueos_guardrail`, `denegaciones_herramienta`, `derivaciones` | Respuestas bloqueadas por el servidor, llamadas a herramientas rechazadas por validación y nuevas derivaciones a ejecutivos. Una denegación o una derivación esperada puede ocurrir en un caso exitoso. |
| `motivos_fin`, `detalle_llamadas` | Motivo normalizado devuelto por cada llamada al modelo, incluidos rechazos del modelo (`refusal`) y agotamiento del límite de salida (`max_tokens`). |
| `respuestas_seguras` | Turnos que devolvieron la respuesta genérica de contingencia del servidor, por ejemplo cuando el modelo agotó el límite de salida. |
| `latencia_conversacion_ms` | p50 y p95 del tiempo total por caso, medidos con reloj monotónico y percentil de rango más próximo. Incluye preparar la base del caso, resolver todos los turnos, ejecutar las herramientas y comprobar el resultado. Las llamadas se hacen en serie. Ollama puede incluir el tiempo de carga del modelo en el primer caso. |
| `modelo_solicitado`, `llamadas_por_modelo`, `versiones` | Identificador pedido y modelos devueltos por el proveedor. Para Ollama se registran también el digest de la instalación local y la versión del servidor. Si el proveedor no devuelve el modelo, el identificador observado queda como desconocido. |
| `uso_tokens`, `llamadas_con_uso` | Tokens reportados por el proveedor y número de llamadas con datos de uso. Los tokens de entrada nueva, salida y caché se registran por separado. Si falta el uso de alguna llamada, el agregado asociado es `null`. Los modelos usan tokenizadores distintos. |
| `costo_api_usd`, `costo_api_usd_por_conversacion` | Estimación variable de API total y promedio según el uso medido. Cada conversación también tiene su estimación individual. |

El límite de salida es de 16.000 tokens por llamada. Claude usa la configuración de esfuerzo del adaptador habitual. OpenAI y Qwen usan el razonamiento predeterminado del modelo configurado. Ollama recibe una ventana de contexto de 32.768 tokens. Estas decisiones, el hardware, la red y la carga del proveedor pueden afectar la latencia. Si mide en Ollama, puede registrar el hardware y cualquier ajuste adicional con `COBRANZA_NOTA_ENTORNO`.

## Tarifas

Para estimar el costo, defina `COBRANZA_PRECIOS_USD_POR_MILLON` como un objeto JSON. Cada clave debe tener el formato `claude:<modelo-devuelto>` u `openai:<modelo-devuelto>`. En el objeto de cada modelo indique tarifas numéricas en USD por un millón de tokens y use las categorías de la tabla.

| Categoría | Significado |
| --- | --- |
| `entrada` | Entrada nueva. En OpenAI se descuentan de la entrada total los tokens leídos de caché. |
| `salida` | Salida total reportada, incluido el razonamiento cuando forma parte del total del proveedor. |
| `cache_lectura` | Lectura de caché. Se requiere una tarifa si hay tokens en esta categoría. |
| `cache_escritura` | Escritura de caché. Se requiere una tarifa si hay tokens en esta categoría. |

El cálculo multiplica cada categoría por su tarifa, divide entre un millón y suma las llamadas de la conversación. Claude puede devolver distintos modelos por el mecanismo de fallback, por lo que cada llamada usa el precio del modelo devuelto. Si faltan tarifas o tokens suficientes, la estimación correspondiente aparece como `null`. Para guionado y Ollama local, `0` representa el costo variable de API. El cálculo excluye infraestructura local, cuotas fijas, descuentos de cuenta e impuestos. Compruebe las tarifas del modelo y del servicio antes de medir. [Tarifas de Anthropic](https://platform.claude.com/docs/en/about-claude/pricing) · [Tarifas de OpenAI](https://openai.com/api/pricing/)

Los formatos de los dos adaptadores adicionales se describen en [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) y [Tool calling de Ollama](https://docs.ollama.com/capabilities/tool-calling).
