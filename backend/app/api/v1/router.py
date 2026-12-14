from fastapi import APIRouter

from app.api.v1.datasets import router as datasets_router
from app.api.v1.deletion import router as deletion_router
from app.api.v1.jobs import router as jobs_router
from app.api.v1.planner import router as planner_router
from app.api.v1.projects import router as projects_router
from app.api.v1.sources import router as sources_router
from app.api.v1.system import router as system_router
from app.api.v1.uploads import router as uploads_router

router = APIRouter()
router.include_router(system_router)
router.include_router(projects_router)
router.include_router(jobs_router)
router.include_router(datasets_router)
router.include_router(deletion_router)
router.include_router(sources_router)
router.include_router(uploads_router)
router.include_router(planner_router)
