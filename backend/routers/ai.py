"""AI assessment endpoint matching the Lab 2 OpenAPI contract."""

import logging
import sqlite3
from time import perf_counter
from uuid import uuid4

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool

from backend.limits import assess_with_limits
from backend.storage import save_assessment
from ml.models.baseline import assess, prepare_segments
from ml.models.evidence_policy import review_question
from ml.prompts_v2 import split_segments
from ml.tracing.telemetry import observe

router = APIRouter()
logger = logging.getLogger(__name__)


def storage_unavailable(assessment_id, error):
    logger.warning("Assessment storage unavailable: %s (%s)", assessment_id, type(error).__name__)
    observe("api", {"assessment_id": assessment_id, "status": "storage_unavailable"})
    return JSONResponse(
        status_code=503,
        content={"code": "storage_unavailable", "message": "Retry when storage is back"},
        headers={"Retry-After": "30"},
    )


class Requirement(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,39}$")
    text: str = Field(min_length=1, max_length=250)


class AssessmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    vacancy_revision: str = Field(min_length=1, max_length=80)
    requirements: list[Requirement] = Field(min_length=1, max_length=8)
    resume_text: str = Field(min_length=1, max_length=16000)

    @field_validator("requirements")
    @classmethod
    def unique_ids(cls, requirements):
        if len({item.id for item in requirements}) != len(requirements):
            raise ValueError("Requirement IDs must be unique")
        return requirements


@router.post("/v1/ai/assessments")
async def assess_resume(payload: AssessmentRequest):
    started = perf_counter()
    assessment_id = str(uuid4())
    requirements = [item.model_dump() for item in payload.requirements]
    try:
        citations, reason = await assess_with_limits(assess, assessment_id, requirements, payload.resume_text)
    except (OSError, sqlite3.Error) as exc:
        return storage_unavailable(assessment_id, exc)
    segments = split_segments(prepare_segments(payload.resume_text))
    findings = []
    for item in requirements:
        if item["id"] in citations:
            finding = {"status": "evidenced", "evidence": citations[item["id"]]}
        else:
            finding = {
                "status": "needs_review",
                "question": review_question(item["id"], item["text"], segments),
            }
        findings.append({"requirement_id": item["id"], **finding})
    result = {"assessment_id": assessment_id, "state": "manual_review" if reason else "evidence_ready", "findings": findings}
    if reason:
        result["reason"] = reason
    # The model can propose evidence only. Application code owns the write.
    try:
        await run_in_threadpool(save_assessment, result)
    except (OSError, sqlite3.Error) as exc:
        return storage_unavailable(assessment_id, exc)
    observe("api", {
        "assessment_id": assessment_id,
        "status": result["state"],
        "latency_ms": round((perf_counter() - started) * 1000, 2),
    }, alert=reason if reason in {"model_timeout", "budget_limit"} else None)
    return result
