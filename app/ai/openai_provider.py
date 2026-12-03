import json
import os

from openai import AsyncOpenAI

from .provider import AIProvider


class OpenAIProvider(AIProvider):

    def __init__(self):
        api_key = os.getenv("OPENAI_API_KEY")

        if not api_key:
            raise RuntimeError(
                "OPENAI_API_KEY environment variable is not configured"
            )

        self.client = AsyncOpenAI(api_key=api_key)

    async def generate(self, prompt: str):

        response = await self.client.responses.create(
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            input=prompt,
        )

        text = response.output_text

        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {
                "raw_response": text
            }