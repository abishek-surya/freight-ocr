import logging
from contextlib import asynccontextmanager

import redis
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import create_engine, text

from app.config import settings
from app.routers import documents

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

engine = create_engine(settings.database_url, pool_pre_ping=True)
redis_client = redis.Redis(
    host=settings.redis_host,
    port=settings.redis_port,
    decode_responses=True,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("API starting up...")
    yield
    logger.info("API shutting down...")


app = FastAPI(
    title="Freight OCR API",
    description="Extracts structured data from Indian freight documents.",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS: allow the demo HTML page (loaded via file:// or any localhost origin)
# to call this API from the browser. For production, tighten allow_origins
# to specific domains.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(documents.router)


@app.get("/")
def root():
    return {"service": "freight-ocr-api", "version": "0.1.0"}


@app.get("/health")
def health():
    """Confirms the API can reach Postgres and Redis."""
    status = {"api": "ok", "postgres": "unknown", "redis": "unknown"}

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        status["postgres"] = "ok"
    except Exception as e:
        logger.error("Postgres health check failed: %s", e)
        status["postgres"] = f"error: {type(e).__name__}"

    try:
        if redis_client.ping():
            status["redis"] = "ok"
    except Exception as e:
        logger.error("Redis health check failed: %s", e)
        status["redis"] = f"error: {type(e).__name__}"

    overall_ok = all(v == "ok" for v in status.values())
    return {
        "status": "ok" if overall_ok else "degraded",
        "components": status,
    }
