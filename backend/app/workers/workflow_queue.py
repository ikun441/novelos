import asyncio
import logging
import math
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone

from backend.app.core.unit_of_work import UnitOfWork


MAX_ACTIVE_RUNS = 2
POLL_SECONDS = 1.0
logger = logging.getLogger("novelos.workflows")


class WorkflowQueue:
    def __init__(
        self,
        work_factory: Callable[[], UnitOfWork],
        execute: Callable[[str], Awaitable[bool]],
        *,
        limit: int = MAX_ACTIVE_RUNS,
        poll_seconds: float = POLL_SECONDS,
    ) -> None:
        if limit < 1 or not math.isfinite(poll_seconds) or poll_seconds <= 0:
            raise ValueError("Invalid workflow queue limits")
        self._work_factory = work_factory
        self._execute = execute
        self._limit = limit
        self._poll_seconds = poll_seconds
        self._wake = asyncio.Event()
        self._active: dict[str, asyncio.Task[None]] = {}
        self._supervisor: asyncio.Task[None] | None = None
        self._closing = False

    def start(self) -> None:
        if self._supervisor is None and not self._closing:
            self._supervisor = asyncio.create_task(self._serve(), name="workflow-queue")

    def notify(self) -> None:
        self._wake.set()

    def _queued(self, active: tuple[str, ...], before: str | None) -> tuple[str, ...]:
        with self._work_factory() as work:
            return work.workflows.queued_ids(self._limit - len(active), active, before)

    async def _dispatch(self, run_id: str) -> None:
        try:
            if await self._execute(run_id):
                self.notify()
        except Exception as error:
            logger.error("Workflow dispatch failed: %s", type(error).__name__)
        finally:
            self._active.pop(run_id, None)

    async def _serve(self) -> None:
        before = None
        while not self._closing:
            self._wake.clear()
            if len(self._active) < self._limit:
                try:
                    candidates = await asyncio.to_thread(self._queued, tuple(self._active), before)
                    if self._closing:
                        return
                    for run_id in candidates:
                        self._active[run_id] = asyncio.create_task(self._dispatch(run_id), name="workflow-run")
                except Exception as error:
                    logger.error("Workflow queue scan failed: %s", type(error).__name__)
            try:
                async with asyncio.timeout(self._poll_seconds):
                    await self._wake.wait()
                before = None
            except TimeoutError:
                before = (datetime.now(timezone.utc) - timedelta(seconds=self._poll_seconds)).isoformat()

    async def close(self) -> None:
        self._closing = True
        self.notify()
        active = tuple(self._active.values())
        for task in active:
            task.cancel()
        if self._supervisor is not None:
            await asyncio.gather(self._supervisor, *active, return_exceptions=True)
        self._active.clear()
