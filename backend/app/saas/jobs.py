"""Two bounded analysis workers; admission remains held until real work finishes."""

import asyncio
import contextvars
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress

from app.saas import usage

_guard = threading.Lock()
_pool = None
_slots = threading.BoundedSemaphore(2)
_cancellations = {}


class _AccountCancelled(Exception):
    pass


def cancel_user(ident):
    with _guard:
        for user_id, event in _cancellations.values():
            if user_id == ident:
                event.set()


async def analyze(url, cfg, op):
    global _pool
    from fastapi import HTTPException

    from app import database, main
    from app.saas.context import principal

    user = principal.get()
    cancellation = threading.Event()

    async def run_core():
        async def watch():
            while not cancellation.is_set():
                await asyncio.sleep(0.1)

        core = asyncio.create_task(main.analyze_repository(url))
        watcher = asyncio.create_task(watch())
        try:
            await asyncio.wait({core, watcher}, return_when=asyncio.FIRST_COMPLETED)
            if cancellation.is_set():
                core.cancel()
                with suppress(asyncio.CancelledError):
                    await core
                raise _AccountCancelled
            return await core
        finally:
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher

    if not _slots.acquire(blocking=False):
        usage.finish(op, "failed", error_category="capacity")
        raise HTTPException(503, "Analysis capacity is busy.")

    def worker():
        try:
            from app.saas.models import User

            with database.SessionLocal() as session:
                current = session.get(User, user["id"])
                if current is None or current.status != "active":
                    raise _AccountCancelled
            result = asyncio.run(run_core())
            database.save_analysis(result.model_dump(mode="json"))
            usage.finish(op, analysis_id=result.id)
            return result
        except _AccountCancelled:
            usage.finish(op, "cancelled", error_category="account_deleted")
            raise HTTPException(
                409, "Analysis cancelled because the account was deleted."
            ) from None
        except BaseException:
            usage.finish(op, "failed", error_category="analysis_failed")
            raise
        finally:
            with _guard:
                _cancellations.pop(op, None)

    work_lease = None
    try:
        if cfg.deployment_profile == "render_free":
            candidate = main.app.state.cloud_lease
            candidate.acquire()
            work_lease = candidate
        context = contextvars.copy_context()
        with _guard:
            _cancellations[op] = (user["id"], cancellation)
            if _pool is None:
                _pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="repoguard-analysis")
            future = _pool.submit(context.run, worker)
    except BaseException:
        if work_lease:
            work_lease.release()
        with _guard:
            _cancellations.pop(op, None)
        _slots.release()
        usage.finish(op, "failed", error_category="submission_failed")
        raise
    future.add_done_callback(lambda _: _slots.release())
    if work_lease:
        future.add_done_callback(lambda _: work_lease.release())
    # A request timeout never cancels a live worker or releases its durable admission.
    try:
        return await asyncio.wait_for(
            asyncio.shield(asyncio.wrap_future(future)), cfg.analysis_deadline_seconds
        )
    except TimeoutError:
        raise HTTPException(
            504, "Analysis is still finishing; check history and usage before retrying."
        ) from None


def close_jobs():
    global _pool
    with _guard:
        pool, _pool = _pool, None
    if pool:
        pool.shutdown(wait=True, cancel_futures=False)
