"""Cancellation behavior for SDM executor and rollback orchestration helpers."""

from __future__ import annotations

import asyncio

import pytest

from custom_components.smart_device_manager.core.async_utils import (
    async_wait_for_completion,
)


@pytest.mark.asyncio
async def test_wait_for_completion_defers_repeated_cancellation_until_child_finishes():
    """A second shutdown cancellation must not interrupt protected recovery work."""
    started = asyncio.Event()
    release = asyncio.Event()
    finished = asyncio.Event()

    async def protected_recovery():
        started.set()
        await release.wait()
        finished.set()
        return "restored"

    parent = asyncio.create_task(
        async_wait_for_completion(protected_recovery())
    )
    try:
        await asyncio.wait_for(started.wait(), timeout=1)

        parent.cancel()
        await asyncio.sleep(0)
        assert not parent.done()
        assert not finished.is_set()

        # Home Assistant shutdown can issue another cancellation while the
        # first cancellation is already being deferred by the helper.
        parent.cancel()
        await asyncio.sleep(0)
        assert not parent.done()
        assert not finished.is_set()

        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(parent, timeout=1)

        assert finished.is_set()
    finally:
        release.set()
        if not parent.done():
            parent.cancel()
            await asyncio.gather(parent, return_exceptions=True)
