from typing import Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class ModelProvider(Protocol):
    async def structured(self, system: str, user: str, schema: type[T]) -> T: ...
    async def tool_demo(self, user: str) -> str: ...
