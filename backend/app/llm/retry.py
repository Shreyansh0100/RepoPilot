import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")


async def retry_transient[T](
    operation: Callable[[], Awaitable[T]], retryable: tuple[type[Exception], ...]
) -> T:
    for attempt in range(3):
        try:
            return await operation()
        except retryable:
            if attempt == 2:
                raise
            await asyncio.sleep(0.5 * 2**attempt)
    raise RuntimeError("Unreachable")
