from pydantic import BaseModel, Field
from typing import List


class SubTask(BaseModel):
    title: str = Field(..., description="Actionable subtask title")
    description: str = Field(..., description="Short explanation of the subtask")
    estimated_minutes: int = Field(
        ...,
        ge=1,
        description="Estimated time required in minutes"
    )


class TaskBreakdownResponse(BaseModel):
    task_id: int
    task_title: str
    summary: str
    subtasks: List[SubTask]
    total_estimated_minutes: int