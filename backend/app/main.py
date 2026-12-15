from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import router
from .config import CORS_ORIGINS
from .telemetria import instrumentar_http, telemetria


@asynccontextmanager
async def lifespan(app: FastAPI):
    with telemetria("agente-cobranza-api") as trazador:
        app.state.trazador = trazador
        yield


app = FastAPI(
    title="Agente de cobranza",
    lifespan=lifespan,
    telemetry={"auto_configure": False, "tracing": False, "metrics": False, "logs": False},
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)
app.middleware("http")(instrumentar_http)
app.include_router(router)
