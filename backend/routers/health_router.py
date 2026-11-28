from __future__ import annotations

from fastapi import APIRouter

from config.config import settings
from modules import ai_module

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict:
    return {"status": "ok", "app": settings.app.name, "environment": settings.app.environment,
            "ai_provider": "azure" if ai_module.azure_configured() else "mock"}
