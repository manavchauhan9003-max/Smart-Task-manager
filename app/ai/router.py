from fastapi import APIRouter, Depends, HTTPException

from .schemas import TaskBreakdownResponse
from .service import AIService

router = APIRouter(
    prefix="/ai",
    tags=["AI"]
)


@router.post(
    "/tasks/{task_id}/breakdown",
    response_model=TaskBreakdownResponse
)
async def breakdown_task(
    task_id: int,
    # current_user = Depends(get_current_user)
):

    # 1. Fetch task from database
    # 2. Verify task belongs to current user
    # 3. Call AIService
    # 4. Return structured response

    ...