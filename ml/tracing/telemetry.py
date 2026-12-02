"""Bounded operational telemetry without resume text or model responses."""

import logging
from collections import Counter, deque
from datetime import datetime, timezone
from threading import Lock

_LOG = logging.getLogger("uvicorn.error")
_LOCK = Lock()
_COUNTS = Counter()
_EVENTS = deque(maxlen=50)
_ALERTS = deque(maxlen=20)


def observe(stage, fields, *, alert=None):
    item = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "stage": stage,
        **fields,
    }
    with _LOCK:
        _EVENTS.appendleft(item)
        _COUNTS[f"{stage}.{item['status']}"] += 1
        if stage == "model":
            _COUNTS["model.input_tokens"] += item.get("input_tokens") or 0
            _COUNTS["model.output_tokens"] += item.get("output_tokens") or 0
        if alert:
            _COUNTS[f"alert.{alert}"] += 1
            _ALERTS.appendleft({**item, "alert": alert})
    if alert:
        _LOG.warning("%s assessment=%s", alert, item["assessment_id"])


def snapshot():
    with _LOCK:
        return {"metrics": dict(_COUNTS), "logs": list(_EVENTS), "alerts": list(_ALERTS)}
