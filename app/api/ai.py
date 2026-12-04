from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import schemas, models
from app.database import get_db
from app.core.security import get_current_user
from app.crud import tasks as tasks_crud
from app.services import ai_service

router = APIRouter(prefix="/ai", tags=["ai"])


@router.get("/status", response_model=schemas.APIResponse[schemas.AIStatusResponse])
def ai_status():
    """Public: lets the frontend know whether AI features are switched on."""
    return schemas.APIResponse(
        message="AI status retrieved",
        data=schemas.AIStatusResponse(**ai_service.get_status()),
    )


@router.post(
    "/tasks/{task_id}/breakdown",
    response_model=schemas.APIResponse[schemas.TaskBreakdownResponse],
)
def breakdown_task(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    # Ownership-scoped lookup: users can only break down their own tasks.
    task = tasks_crud.get_task_or_404(db, task_id=task_id, owner_id=current_user.id)
    breakdown = ai_service.generate_task_breakdown(task.title, task.description, task.priority)
    return schemas.APIResponse(message="Task breakdown generated", data=breakdown)


@router.post("/plan", response_model=schemas.APIResponse[schemas.DailyPlanResponse])
def plan_my_day(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    tasks = tasks_crud.list_tasks(db, owner_id=current_user.id)
    plan = ai_service.generate_daily_plan(tasks)
    return schemas.APIResponse(message="Daily plan generated", data=plan)


@router.post("/tasks/parse", response_model=schemas.APIResponse[schemas.AITaskSuggestion])
def parse_task(
    body: schemas.AITaskParseRequest,
    current_user: models.User = Depends(get_current_user),
):
    """Turns free text into a task draft. Does NOT save it -- the UI lets the user review first."""
    suggestion = ai_service.parse_task_from_text(body.text)
    return schemas.APIResponse(message="Task draft generated", data=suggestion)
