import logging
import time
import uuid
from typing import Any
from flask import current_app, has_app_context
from redis import Redis
from redis.exceptions import RedisError
from rq import Queue
from rq.job import Job

logger = logging.getLogger(__name__)
from app.extensions import db
from app.models.resumes import Resume, ResumeAnalysis, ResumeSuggestion
from app.models.system import AISetting, AIUsageLog
from app.services.crypto import decrypt_api_key
from app.services.gemini_service import GeminiServiceError, analyze_resume_with_gemini
from app.services.resume_parser import detect_sections

# In-memory job store for synchronous/testing mode when RQ_ASYNC is False
_LOCAL_JOBS: dict[str, dict[str, Any]] = {}


def _get_redis_connection() -> Redis:
    return Redis.from_url(current_app.config["REDIS_URL"])


def _resolve_user_ai_key(user_id: int, session_personal_key: str | None = None) -> tuple[str, str]:
    """Resolve (key_mode, api_key) without ever switching silently between modes."""
    setting = AISetting.query.filter_by(user_id=user_id).first()
    if setting and setting.key_mode == "personal":
        if setting.storage_mode == "persistent":
            key = decrypt_api_key(setting.encrypted_key_reference or "")
            return "personal", key or ""
        return "personal", session_personal_key or ""
    return "application", current_app.config.get("GEMINI_API_KEY", "")


def run_resume_analysis_job(
    user_id: int,
    resume_id: int,
    jd_text: str = "",
    client: Any = None,
    session_personal_key: str | None = None,
) -> dict[str, Any]:
    """Execute Gemini resume analysis and persist validated results + usage log."""
    if not has_app_context():
        from app import create_app

        app = create_app()
        with app.app_context():
            return run_resume_analysis_job(
                user_id,
                resume_id,
                jd_text=jd_text,
                client=client,
                session_personal_key=session_personal_key,
            )

    start_ms = int(time.monotonic() * 1000)
    resume = db.session.get(Resume, resume_id)
    if not resume or resume.user_id != user_id:
        return {"status": "error", "error": "Resume not found."}

    key_mode, api_key = _resolve_user_ai_key(user_id, session_personal_key=session_personal_key)
    model_name = current_app.config.get("GEMINI_MODEL", "")
    prompt_version = current_app.config.get("PROMPT_VERSION", "1.0")
    timeout_s = current_app.config.get("AI_REQUEST_TIMEOUT_SECONDS", 30)

    redis_client = None
    if current_app.config.get("RQ_ASYNC", False):
        try:
            redis_client = _get_redis_connection()
        except Exception:
            redis_client = None

    try:
        validated, cache_hit = analyze_resume_with_gemini(
            resume_text=resume.parsed_text or "",
            api_key=api_key,
            model_name=model_name,
            prompt_version=prompt_version,
            jd_text=jd_text,
            timeout_seconds=timeout_s,
            redis_client=redis_client,
            client=client,
        )

        # Ensure sections are populated
        if not resume.content_json:
            resume.content_json = detect_sections(resume.parsed_text or "")

        analysis = ResumeAnalysis(
            resume_id=resume.resume_id,
            analysis_type="jd_match" if jd_text else "general",
            summary=validated["overall_summary"],
            feedback_json=validated,
            section_scores_json=validated.get("section_scores", {}),
            model_name=model_name,
        )
        db.session.add(analysis)
        db.session.flush()

        for sugg in validated.get("suggestions", []):
            db.session.add(
                ResumeSuggestion(
                    analysis_id=analysis.analysis_id,
                    section=sugg["section"],
                    original_text=sugg.get("original", ""),
                    suggested_text=sugg["suggested"],
                    reason=sugg.get("reason", ""),
                    priority=sugg.get("priority", 1),
                    status="pending",
                )
            )

        duration_ms = int(time.monotonic() * 1000) - start_ms
        db.session.add(
            AIUsageLog(
                user_id=user_id,
                feature="resume_analysis",
                key_mode=key_mode,
                status="Available (cached)" if cache_hit else "Available",
                duration_ms=duration_ms,
            )
        )
        db.session.commit()

        return {
            "status": "Available",
            "analysis_id": analysis.analysis_id,
            "cache_hit": cache_hit,
            "key_mode": key_mode,
        }

    except GeminiServiceError as exc:
        duration_ms = int(time.monotonic() * 1000) - start_ms
        db.session.add(
            AIUsageLog(
                user_id=user_id,
                feature="resume_analysis",
                key_mode=key_mode,
                status=exc.status_label,
                duration_ms=duration_ms,
            )
        )
        db.session.commit()
        return {
            "status": exc.status_label,
            "error": exc.message,
            "key_mode": key_mode,
        }


def enqueue_resume_analysis(
    user_id: int, resume_id: int, jd_text: str = "", session_personal_key: str | None = None
) -> str:
    """Enqueue resume analysis on RQ, falling back to local execution if Redis is unavailable."""
    if current_app.config.get("RQ_ASYNC", False):
        try:
            conn = _get_redis_connection()
            conn.ping()
            q = Queue("ai", connection=conn)
            job = q.enqueue(
                run_resume_analysis_job, user_id, resume_id, jd_text, None, session_personal_key
            )
            job.meta["user_id"] = user_id
            job.save_meta()
            return job.id
        except RedisError as exc:
            logger.warning("Redis unavailable (%s); running AI job locally.", exc)

    job_id = str(uuid.uuid4())
    result = run_resume_analysis_job(
        user_id, resume_id, jd_text=jd_text, session_personal_key=session_personal_key
    )
    _LOCAL_JOBS[job_id] = {
        "user_id": user_id,
        "status": "finished",
        "result": result,
    }
    return job_id


def get_job_status(job_id: str, user_id: int) -> dict[str, Any]:
    """Fetch background job status with strict user ownership check."""
    if job_id in _LOCAL_JOBS:
        entry = _LOCAL_JOBS[job_id]
        if entry["user_id"] != user_id:
            raise PermissionError("Forbidden")
        return {
            "job_id": job_id,
            "status": entry["status"],
            "result": entry["result"],
        }

    if current_app.config.get("RQ_ASYNC", False):
        conn = _get_redis_connection()
        try:
            job = Job.fetch(job_id, connection=conn)
        except Exception as exc:
            raise LookupError("Job not found") from exc

        if job.meta.get("user_id") != user_id:
            raise PermissionError("Forbidden")

        return {
            "job_id": job.id,
            "status": job.get_status(),
            "result": job.result if job.is_finished else None,
        }

    raise LookupError("Job not found")
