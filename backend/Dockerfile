FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
RUN uv pip install --python /app/.venv/bin/python \
    redis==6.4.0 opentelemetry-exporter-otlp-proto-http==1.40.0
COPY . .
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
# Migra, siembra datos ficticios solo si la base está vacía y arranca. Reiniciar los datos: python -m app.seed
CMD ["sh", "-c", "alembic upgrade head && python -m app.seed --si-vacia && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log"]
