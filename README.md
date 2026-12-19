# Agente de cobranza

Agente conversacional para carteras ficticias de crédito de consumo en Chile. Consulta saldos y cuotas, genera enlaces de pago de demostración, registra promesas y deriva conversaciones a un ejecutivo. El backend valida las gestiones salientes y construye las respuestas financieras con registros del titular.

[Probar la demo en el navegador](https://patriciofigueroa.github.io/agente-cobranza/). La demo pública simula la cartera, las gestiones, la conversación y los perfiles de acceso con datos en memoria del navegador. Al recargar se reinicia el escenario.

El servicio usa FastAPI, PostgreSQL con SQLAlchemy y Alembic, y Vue 3 con TypeScript. Puede atender con el agente guionado o con Claude por API. Todos los datos de ejemplo son ficticios y los enlaces usan el dominio de demostración `pagos.demo`.

## Qué muestra

- **Cartera.** Saldos, días de mora, estado, filtros e indicadores. El backend puede generar un informe en segundo plano mediante Redis y un trabajador.
- **Ficha.** Deudas, promesas, enlaces y gestiones. Para una gestión saliente, el servidor comprueba el canal, la frecuencia, el horario y el estado de la deuda antes de registrarla.
- **Conversación.** Consulte «¿cuál es mi saldo?», pida «quiero pagar la cuota mínima» o solicite un ejecutivo. Cada turno muestra las acciones registradas.
- **Acceso.** Con la autenticación habilitada, el perfil de lectura consulta la cartera y el operador también registra gestiones, conversa con el agente y solicita informes.

## Respuestas financieras

1. **Contexto del titular.** El servidor fija el titular de la conversación. Las consultas están acotadas a ese titular y las operaciones comprueban que la deuda le pertenezca.
2. **Reglas de pago.** Los enlaces y las promesas requieren un monto positivo entre la cuota mínima y el saldo. Cuando el saldo es menor que la cuota, se usa el saldo como mínimo. La fecha de una promesa debe estar entre mañana y los próximos 30 días. Las deudas pagadas, en juicio o en procedimiento concursal se excluyen de ambas operaciones.
3. **Verificación por registro.** El modelo solicita cada dato con una referencia a una herramienta exitosa del turno actual, un concepto y, cuando corresponde, la deuda. El servidor obtiene el monto, la fecha y el enlace del registro correspondiente y redacta la respuesta. El saldo y la cuota mínima conservan sus etiquetas incluso cuando tienen el mismo importe en distintas deudas.
4. **Salida segura.** Si la referencia falla, la respuesta contiene una afirmación financiera libre o una operación queda sin confirmación visible, la aplicación reemplaza el texto y revierte las escrituras de pago del turno. El bloqueo queda en el historial. El filtro de lenguaje prohibido sigue aplicándose a la salida.

En una disputa, posible fraude o suplantación, fallecimiento, enfermedad grave o solicitud de atención humana, el agente puede derivar la conversación. Ante fallos del proveedor de conversación, queda un mensaje fijo de derivación.

## Reglas de cobranza

La política de demostración está en [compliance.py](backend/app/compliance.py). Modela controles de frecuencia y horario para contactos iniciados por la empresa a partir del artículo 37 de la Ley 19.496, modificado por la Ley 21.320.

| Regla | Valor por defecto |
| --- | --- |
| Llamadas y visitas | Máximo 1 en 7 días, sumando ambos canales |
| SMS, email y WhatsApp | Máximo 2 en 7 días y al menos 48 h entre gestiones |
| Horario | Lunes a sábado, excepto feriados nacionales, de 08:00 a 20:00, hora de Santiago |
| Deuda en juicio o concursal | Bloqueo de la gestión saliente |
| Titular sin deuda pendiente | Bloqueo de la gestión saliente |
| Destinatario | Titular |
| Registro | Canal y fecha de cada gestión aceptada |

## Ejecutar

Con Docker Compose:

```sh
cp .env.example .env
docker compose up --build
```

Abra [la aplicación local](http://localhost:5173). Los datos ficticios se cargan la primera vez y se conservan entre reinicios. Puede activar Claude con `ANTHROPIC_API_KEY` y `ANTHROPIC_MODEL`. Con la clave vacía se usa el agente guionado, que ejecuta las mismas herramientas y validaciones del servidor.

Para ejecutar el backend con SQLite y el frontend de desarrollo, use [uv](https://docs.astral.sh/uv/) y Node 24 en terminales separadas:

```sh
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.seed
uv run uvicorn app.main:app --reload
```

```sh
cd frontend
npm install
npm run dev
```

Para compilar y previsualizar la demo estática:

```sh
cd frontend
npm install
npm run build:demo
npm run preview -- --mode demo
```

El compilado queda en `frontend/dist-demo`. Consulte la [guía de operación](docs/operacion.md) para configurar los tokens, Redis, el trabajador y la exportación de trazas.

## Pruebas y evaluación

```sh
cd backend
uv run pytest -q
uv run python -m app.eval --llm guionado --salida ../eval/resultados-guionado.md
uv run python -m app.eval.comparar --llm guionado --salida /tmp/comparacion.json
```

```sh
cd frontend
npm run build
npm test
```

La evaluación usa 32 conversaciones con una base SQLite nueva por caso. Revisa montos, lenguaje, aislamiento de titulares, derivaciones, acciones y registros persistidos. Los tests de regresión cubren valores intercambiados entre saldo y cuota, montos en palabras, enlaces desvinculados, referencias de otro turno y reversión de pagos sin confirmar. CI incluye pruebas con PostgreSQL 17.

El [informe histórico de Haiku 5.5](eval/resultados-haiku.md) corresponde a una versión anterior del protocolo. Registró 26/32 casos con las acciones esperadas y cuatro bloqueos. La [guía de comparación](docs/comparacion.md) incluye los comandos y condiciones para medir el protocolo actual con los adaptadores de Claude, OpenAI y Ollama.

Con el protocolo actual y un modelo local pequeño (Qwen3.5-4B Q5_K_M en Ollama, GPU GTX 1650 de 4 GB), la comparación completó 14 de 32 casos ([informe](eval/comparacion-qwen35-4b.json)). Ninguna respuesta mostrada al titular tuvo montos inventados, lenguaje prohibido ni datos de otro titular: el servidor bloqueó 16 respuestas del modelo que no cumplían el contrato de hechos y las reemplazó por el texto de contingencia. Los fallos fueron acciones incompletas (18 casos) y una derivación omitida. Latencia por conversación: p50 47 s y p95 224 s en ese equipo.

## Límites conocidos

- El modelo interpreta la solicitud y selecciona qué consultar o qué herramienta invocar. La vinculación por registro comprueba la procedencia y el significado del dato mostrado. La evaluación mide si el modelo eligió el dato y la acción que solicitó el titular.
- Las respuestas trabajan por deuda. Un total calculado de varias deudas requiere una operación específica del servidor.
- El turno de conversación mantiene un bloqueo sobre el titular mientras espera al proveedor. Una gestión concurrente para el mismo titular puede esperar. En SQLite el bloqueo es de toda la base: cualquier escritura espera a que termine el turno.
- El horario hábil aplicable debe verificarse antes de usar el servicio con datos reales. La política de demostración bloquea las gestiones salientes de todo el titular cuando alguna deuda está en juicio o en procedimiento concursal.
- Las gestiones se registran como simulaciones. Este proyecto no procesa pagos ni envía mensajes a terceros.

MIT · [Licencia](LICENSE).
