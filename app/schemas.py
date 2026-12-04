from pydantic import BaseModel, EmailStr, Field, field_validator
from datetime import datetime
from typing import Optional, Literal, Generic, TypeVar,List

T = TypeVar("T")

# ---------------------------------------------------------------------------
# AI schemas
# NOTE: models used as `response_format` for the LLM deliberately avoid
# min/max constraints -- strict structured-output mode rejects some of them.
# We clean/clamp the values in app/services/ai_service.py instead.
# ---------------------------------------------------------------------------
class AIStatusResponse(BaseModel):
    enabled: bool
    model: Optional[str] = None


class TaskBreakdownResponse(BaseModel):
    subtasks: List[str] = Field(
        ...,
        description="An ordered list of 3-7 concrete, actionable subtasks",
    )


class PlanItem(BaseModel):
    task_id: int = Field(..., description="id of one of the user's existing tasks")
    title: str
    reason: str = Field(..., description="One short sentence: why this task is at this position")


class DailyPlanResponse(BaseModel):
    summary: str = Field(..., description="1-2 sentence overview of the day")
    focus: List[PlanItem] = Field(..., description="Tasks to do today, in recommended order (max 7)")
    tips: List[str] = Field(..., description="0-3 short, practical productivity tips")


class AITaskParseRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)

    @field_validator("text")
    @classmethod
    def text_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Text cannot be blank")
        return value


class AITaskSuggestion(BaseModel):
    title: str = Field(..., description="Short task title, max ~80 characters")
    description: Optional[str] = Field(None, description="Extra details from the text, or null")
    priority: Literal["low", "medium", "high"]


class APIResponse(BaseModel, Generic[T]):
    success: bool = True
    message: str
    data: T = None


class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = Field(None, max_length=2000)
    priority: Literal["low", "medium", "high"] = "medium"

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Title cannot be blank or only whitespace")
        return stripped


class UserCreate(BaseModel):
    username: Optional[str] = None
    name: Optional[str] = None
    email: EmailStr
    password: str = Field(..., min_length=8)


class UserResponse(BaseModel):
    id: int
    username: Optional[str] = None
    name: Optional[str] = None
    email: EmailStr
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


UserLogin = LoginRequest


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class TaskResponse(BaseModel):
    id: int
    title: str
    description: Optional[str] = None
    priority: str
    status: str
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True