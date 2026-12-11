"""Admission and response deadline for local model work."""

import asyncio
import math
import os
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore

from backend.storage import reserve_model_tokens
from ml.models.baseline import MAX_INPUT, MAX_OUTPUT


_MODEL_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="azpu-model")
_MODEL_SLOT = BoundedSemaphore(1)


def _assess_with_budget(assess, assessment_id, requirements, resume_text, daily_budget):
    if not reserve_model_tokens(MAX_INPUT + MAX_OUTPUT, daily_budget):
        return {}, "budget_limit"
    return assess(assessment_id, requirements, resume_text)


async def assess_with_limits(assess, assessment_id, requirements, resume_text):
    if not os.getenv("AZPU_MODEL_PATH"):
        return {}, "model_unavailable"

    timeout = float(os.getenv("AZPU_MODEL_TIMEOUT_SECONDS", "30"))
    daily_budget = int(os.getenv("AZPU_DAILY_TOKEN_BUDGET", "225600"))
    if not math.isfinite(timeout) or timeout <= 0 or daily_budget < 0:
        raise ValueError("Invalid AZPU model limits")
    if not _MODEL_SLOT.acquire(blocking=False):
        return {}, "model_timeout"

    try:
        future = _MODEL_WORKER.submit(_assess_with_budget, assess, assessment_id, requirements,
                                      resume_text, daily_budget)
    except RuntimeError:
        _MODEL_SLOT.release()
        raise

    # A running CPU call retains the slot even when its caller stops waiting.
    future.add_done_callback(lambda _: _MODEL_SLOT.release())
    try:
        return await asyncio.wait_for(asyncio.wrap_future(future), timeout)
    except TimeoutError:
        return {}, "model_timeout"
