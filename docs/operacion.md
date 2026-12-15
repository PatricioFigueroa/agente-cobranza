# Operación de la demo

`docker compose up --build` inicia la API y el panel con datos ficticios. Los dos puertos publicados quedan en `127.0.0.1`. El modo guionado sigue disponible sin credencial de Anthropic.

## Acceso al panel

Para exigir autenticación, establece `COBRANZA_AUTH_REQUIRED=1` y configura dos tokens distintos en `COBRANZA_TOKEN_OPERADOR` y `COBRANZA_TOKEN_LECTURA`. Ejecuta este comando una vez por cada rol y guarda los valores en `.env` o en las variables del proceso.

```sh
python -c 'import secrets; print(secrets.token_urlsafe(32))'
```

Cada token admite de 32 a 128 letras ASCII, números, guiones o guiones bajos. En el panel ingresa el token del rol correspondiente. Los clientes HTTP envían `Authorization: Bearer <token>` y pueden consultar el rol con `GET /api/sesion`.

| Rol | Cartera, fichas, conversaciones e informes | Enviar turnos, registrar gestiones y solicitar informes |
| --- | --- | --- |
| Lectura | Sí | |
| Operador | Sí | Sí |

Cuando ambos tokens están vacíos y `COBRANZA_AUTH_REQUIRED=0`, la API habilita el rol operador para la demo local. Una configuración parcial o inválida cierra las rutas de operación con 503. Con los dos tokens válidos, un token faltante o incorrecto recibe 401 y un intento de escritura desde lectura recibe 403. `GET /api/health` es público y responde una vez que el servidor acepta solicitudes.

Los tokens se comparten por rol. Para acceso fuera de esta máquina, exige la autenticación, usa HTTPS y configura rotación de secretos. Las rutas se diseñaron para la cartera ficticia completa, sin permisos por persona o por deudor.

## Resumen e informes

`GET /api/cartera/resumen` calcula el saldo total, los deudores, las derivaciones, las gestiones y las promesas vigentes en la base de datos. Cada persona cuenta una vez en su estado de deuda más grave. El resumen informa si la cola está configurada.

Para iniciar Redis y el trabajador con Compose, configura `COBRANZA_REDIS_URL=redis://redis:6379/0` en `.env` o en el comando.

```sh
COBRANZA_REDIS_URL=redis://redis:6379/0 docker compose --profile informes up --build
```

`POST /api/cartera/informes` solicita un informe y devuelve 202 con un identificador aleatorio. `GET /api/cartera/informes/{id}` devuelve el estado y, cuando termina, los mismos conteos de cartera calculados al procesar el trabajo. Los trabajos y sus resultados caducan una hora después de la solicitud. Redis guarda identificadores de informes y conteos agregados. La cola admite hasta 100 trabajos pendientes.

El trabajador recupera un informe si otro proceso lo toma y deja pasar un minuto sin confirmarlo. La recuperación puede repetir la consulta agregada, que solo lee la base. Si la consulta falla, el informe queda en estado `fallido` y el operador puede solicitar otro. Una cola desactivada, llena o inaccesible devuelve 503 al solicitar un informe. El resumen directo sigue disponible mientras responda la base.

## OpenTelemetry

Configura `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` con la URL del receptor OTLP por HTTP, incluida la ruta `/v1/traces`. `OTEL_EXPORTER_OTLP_TRACES_HEADERS` admite las credenciales del receptor si las necesita. Compose pasa las variables tanto a la API como al trabajador. Con el receptor sin configurar, los procesos arrancan con la exportación desactivada.

Las trazas registran duración, plantilla de ruta, método y estado HTTP. En los turnos incluyen modo del modelo, cantidad de acciones, bloqueo y derivación. En el trabajador incluyen el estado del informe. Las trazas omiten cuerpos de solicitudes, respuestas, identificadores de casos, datos de contacto, cabeceras y excepciones. Para trazas locales, usa un receptor en una dirección alcanzable desde los contenedores. El exportador envía en lotes y espera hasta tres segundos por solicitud de exportación.

## Pruebas

```sh
cd backend
uv run pytest -q tests/test_operacion.py
```

Las pruebas de operación incluyen roles, CORS, conteos, recuperación de trabajos y exportación OTLP a un receptor HTTP de prueba en bucle local. Los casos de integración requieren las dependencias adicionales que usa la imagen.

```sh
uv sync --frozen
uv pip install redis==6.4.0 opentelemetry-exporter-otlp-proto-http==1.40.0
COBRANZA_TEST_REDIS_URL=redis://127.0.0.1:6379/0 uv run --no-sync pytest -q tests/test_operacion.py
```

El flujo de GitHub Actions **Integraciones de operación** prepara Redis y PostgreSQL para esas pruebas. El receptor OTLP de prueba se ejecuta dentro del mismo proceso de pruebas.
