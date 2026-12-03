from abc import ABC, abstractmethod
from typing import Any


class AIProvider(ABC):

    @abstractmethod
    async def generate(self, prompt: str) -> Any:
        pass