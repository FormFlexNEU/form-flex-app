import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.copilot.api import router as copilot_router
from app.db import Base, engine
from app.routers import admin, patients, pt, sessions

logging.basicConfig(level=logging.INFO)

settings = get_settings()

app = FastAPI(title="FormFlex API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(sessions.router)
app.include_router(patients.router)
app.include_router(pt.router)
app.include_router(admin.router)
app.include_router(copilot_router)

if settings.database_url.startswith("sqlite"):
    # Local dev convenience. Postgres environments use Alembic migrations.
    Base.metadata.create_all(engine)


@app.get("/health", tags=["meta"])
def health():
    return {"ok": True, "data_source": settings.data_source, "ai_enabled": settings.ai_enabled}
