from .provider import AIProvider


class AIService:

    def __init__(self, provider: AIProvider):
        self.provider = provider

    async def breakdown_task(
        self,
        title: str,
        description: str | None = None,
        priority: str | None = None,
    ):

        prompt = self._build_breakdown_prompt(
            title=title,
            description=description,
            priority=priority,
        )

        return await self.provider.generate(prompt)

    def _build_breakdown_prompt(
        self,
        title: str,
        description: str | None,
        priority: str | None,
    ):

        return f"""
You are an intelligent productivity assistant.

Break the following task into practical actionable subtasks.

Task title:
{title}

Description:
{description or "No description provided"}

Priority:
{priority or "Not specified"}

Generate between 3 and 7 subtasks.

Each subtask must contain:
- title
- description
- estimated_minutes

Also provide:
- summary
- total_estimated_minutes

Return ONLY valid JSON.

Expected format:

{{
    "summary": "...",
    "subtasks": [
        {{
            "title": "...",
            "description": "...",
            "estimated_minutes": 30
        }}
    ],
    "total_estimated_minutes": 30
}}
"""