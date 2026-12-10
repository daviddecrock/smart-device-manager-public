"""Cancellation-safe wrappers for Home Assistant executor work."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any


async def async_wait_for_completion(
    awaitable: Awaitable[Any], *, propagate_cancellation: bool = True
) -> Any:
    """Let an operation finish before propagating task cancellation.

    Shielding prevents cancellation of the asyncio wrapper from cancelling the
    executor future. Repeated cancellation requests are also deferred until the
    operation has reached a terminal state.
    """
    task = asyncio.ensure_future(awaitable)
    cancellation: asyncio.CancelledError | None = None

    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as err:
            cancellation = err

    result = task.result()
    if cancellation is not None and propagate_cancellation:
        raise cancellation
    return result


async def async_add_executor_job_and_wait(
    hass: Any, target: Callable[..., Any], *args: Any
) -> Any:
    """Run executor work to completion before allowing cancellation to escape."""
    return await async_wait_for_completion(hass.async_add_executor_job(target, *args))
