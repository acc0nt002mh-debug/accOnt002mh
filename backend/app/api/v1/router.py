from fastapi import APIRouter

from app.api.v1.projects import router as projects_router
from app.api.v1.sources import router as sources_router
from app.api.v1.system import router as system_router

router = APIRouter()
router.include_router(system_router)
router.include_router(projects_router)
router.include_router(sources_router)
