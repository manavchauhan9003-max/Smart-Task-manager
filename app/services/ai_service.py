"""
AI service layer -- the ONLY place in the backend that talks to an LLM.

Routes never import the OpenAI SDK directly; they call the functions in
this module and get back validated Pydantic objects (or an AIServiceError).

Phase 1: client setup, error mapping, structured-output helper, status
Phase 2: task breakdown
"""
import json
import logging
from typing import List, Type, TypeVar

import openai
from openai import OpenAI
from pydantic import BaseModel, ValidationError

from app.core.config import settings
from app import schemas

logger = logging.getLogger("smart_task_manager.ai")

M = TypeVar("M", bound=BaseModel)


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------
class AIServiceError(Exception):
    """Base AI error. `message` is safe to show to end users."""

    status_code = 502
    code = "AI_SERVICE_ERROR"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class AINotConfiguredError(AIServiceError):
    status_code = 503
    code = "AI_NOT_CONFIGURED"


class AIProviderError(AIServiceError):
    status_code = 502
    code = "AI_PROVIDER_ERROR"


class AIRateLimitError(AIServiceError):
    status_code = 429
    code = "AI_RATE_LIMITED"


# --------------------------------------------------------------------------
# Client
# --------------------------------------------------------------------------
# Built lazily so the app still boots when OPENAI_API_KEY is missing.
_client: OpenAI | None = None


def _get_client() -> OpenAI:
    global _client
    if not settings.ai_enabled:
        raise AINotConfiguredError(
            "AI is not configured on this server. Set OPENAI_API_KEY in the "
            "environment (.env locally, or your hosting provider's env vars) "
            "and restart the server."
        )
    if _client is None:
        _client = OpenAI(
            api_key=settings.OPENAI_API_KEY.strip(),
            base_url=(settings.OPENAI_BASE_URL or None),
            timeout=settings.AI_TIMEOUT_SECONDS,
            max_retries=1,
        )
    return _client


def get_status() -> dict:
    return {
        "enabled": settings.ai_enabled,
        "model": settings.AI_MODEL if settings.ai_enabled else None,
    }


def _translate_openai_error(exc: Exception) -> AIServiceError:
    """Turn SDK exceptions into user-safe errors (never leaks the key)."""
    logger.error("AI provider call failed: %s: %s", type(exc).__name__, exc)

    if isinstance(exc, openai.AuthenticationError):
        return AIProviderError(
            "The AI provider rejected the API key. Check OPENAI_API_KEY."
        )
    if isinstance(exc, openai.PermissionDeniedError):
        return AIProviderError(
            "The API key does not have access to this model. Check AI_MODEL."
        )
    if isinstance(exc, openai.NotFoundError):
        return AIProviderError(
            f"AI model '{settings.AI_MODEL}' was not found. Check AI_MODEL."
        )
    if isinstance(exc, openai.RateLimitError):
        return AIRateLimitError(
            "AI rate limit or quota exceeded. Check your provider billing/quota, "
            "or try again in a minute."
        )
    if isinstance(exc, openai.APITimeoutError):
        return AIProviderError("The AI provider took too long to respond. Try again.")
    if isinstance(exc, openai.APIConnectionError):
        return AIProviderError("Could not reach the AI provider. Try again.")
    return AIProviderError("The AI service is currently unavailable. Please try again.")


# --------------------------------------------------------------------------
# Structured output helper
# --------------------------------------------------------------------------
def _structured_completion(system: str, user: str, output_model: Type[M]) -> M:
    """
    Ask the model for JSON matching `output_model` and return a validated
    instance.

    1st try: native Structured Outputs (`chat.completions.parse`).
    Fallback: plain JSON mode + schema in the prompt -- for OpenAI-compatible
    providers / older models that don't support json_schema.
    """
    client = _get_client()
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]

    try:
        completion = client.chat.completions.parse(
            model=settings.AI_MODEL,
            messages=messages,
            response_format=output_model,
            temperature=0.4,
        )
        message = completion.choices[0].message
        if getattr(message, "refusal", None):
            raise AIProviderError("The AI declined this request. Try rephrasing the task.")
        if message.parsed is not None:
            return message.parsed
        logger.warning("Structured output returned no parsed object; falling back to JSON mode")
    except AIServiceError:
        raise
    except openai.BadRequestError as exc:
        # Usually "response_format json_schema not supported" -> fall back below.
        logger.warning("Structured outputs not supported (%s); falling back to JSON mode", exc)
    except openai.LengthFinishReasonError:
        logger.warning("Structured output was truncated; falling back to JSON mode")
    except openai.OpenAIError as exc:
        raise _translate_openai_error(exc) from exc

    # ---- Fallback: JSON mode -------------------------------------------
    schema = json.dumps(output_model.model_json_schema())
    fallback_messages = [
        {
            "role": "system",
            "content": f"{system}\n\nRespond with ONLY a JSON object that matches this JSON schema:\n{schema}",
        },
        {"role": "user", "content": user},
    ]
    try:
        completion = client.chat.completions.create(
            model=settings.AI_MODEL,
            messages=fallback_messages,
            response_format={"type": "json_object"},
            temperature=0.4,
        )
    except openai.OpenAIError as exc:
        raise _translate_openai_error(exc) from exc

    text = (completion.choices[0].message.content or "").strip()
    # Some providers wrap JSON in ```json fences.
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    try:
        return output_model.model_validate_json(text)
    except ValidationError as exc:
        logger.error("AI returned JSON that failed validation: %s | raw=%r", exc, text[:500])
        raise AIProviderError("The AI returned an unexpected response. Please try again.") from exc


def _clean_list(items: List[str], limit: int) -> List[str]:
    seen, out = set(), []
    for item in items:
        s = " ".join(str(item).split()).strip(" -•*")
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s[:255])
    return out[:limit]


# --------------------------------------------------------------------------
# Phase 2: Task breakdown
# --------------------------------------------------------------------------
_BREAKDOWN_SYSTEM = (
    "You are a productivity assistant inside a task manager. You break a task "
    "into 3-7 clear, concrete, actionable subtasks, in the order they should be "
    "done. Each subtask is a short imperative phrase (max ~12 words) that could "
    "be a task title on its own. Only include work directly related to the given "
    "task -- do not invent unrelated work. Write in the same language as the task."
)


def generate_task_breakdown(
    title: str,
    description: str | None = None,
    priority: str | None = None,
) -> schemas.TaskBreakdownResponse:
    prompt = f"Task title: {title}"
    if description:
        prompt += f"\nTask description: {description}"
    if priority:
        prompt += f"\nPriority: {priority}"
    prompt += "\n\nBreak this task down into actionable subtasks."

    result = _structured_completion(_BREAKDOWN_SYSTEM, prompt, schemas.TaskBreakdownResponse)
    subtasks = _clean_list(result.subtasks, limit=10)
    if not subtasks:
        raise AIProviderError("The AI couldn't produce subtasks for this task. Try adding a description.")
    return schemas.TaskBreakdownResponse(subtasks=subtasks)
