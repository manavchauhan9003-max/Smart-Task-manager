from fastapi import APIRouter

from app import schemas
from app.services import ai_service

router = APIRouter(prefix="/ai", tags=["ai"])


@router.get("/status", response_model=schemas.APIResponse[schemas.AIStatusResponse])
def ai_status():
    """Public: lets the frontend know whether AI features are switched on."""
    return schemas.APIResponse(
        message="AI status retrieved",
        data=schemas.AIStatusResponse(**ai_service.get_status()),
    )
