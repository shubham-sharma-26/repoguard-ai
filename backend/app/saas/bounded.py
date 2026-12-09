"""No-queue native execution. Timeout never frees an in-flight native slot."""

import asyncio
import contextvars
import threading
from concurrent.futures import ThreadPoolExecutor

_native = None
_guard = threading.Lock()
_slots = threading.BoundedSemaphore(2)


async def run_native(function, *args):
    from app.services.rag import ProviderError

    if not _slots.acquire(blocking=False):
        raise ProviderError("Local/provider inference capacity is busy.", category="capacity")
    global _native
    try:
        context = contextvars.copy_context()
        with _guard:
            if _native is None:
                _native = ThreadPoolExecutor(max_workers=2, thread_name_prefix="repoguard-native")
            future = _native.submit(context.run, function, *args)
    except BaseException:
        _slots.release()
        raise
    future.add_done_callback(lambda _: _slots.release())
    return await asyncio.shield(asyncio.wrap_future(future))


def close_native():
    global _native
    with _guard:
        executor, _native = _native, None
    if executor:
        executor.shutdown(wait=True, cancel_futures=False)
