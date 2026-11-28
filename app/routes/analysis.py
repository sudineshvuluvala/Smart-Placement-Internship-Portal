from datetime import timedelta
from flask import Blueprint, current_app, jsonify, render_template, request, session
from flask_login import current_user, login_required
from app.extensions import db
from app.models.base import utcnow
from app.models.jobs import JobDescription, JobSkill
from app.models.learning import SkillGapReport
from app.models.resumes import Resume, ResumeAnalysis, ResumeSuggestion
from app.models.skills import SkillMaster, StudentSkill
from app.models.system import AIUsageLog
from app.services.jd_matcher import evaluate_resume_against_jd, seed_default_skills
from app.services.security import has_active_consent, role_required
from app.tasks.ai_tasks import enqueue_resume_analysis, get_job_status

analysis_bp = Blueprint("analysis", __name__)


def _daily_ai_usage_count(user_id: int) -> int:
    since = utcnow() - timedelta(hours=24)
    return AIUsageLog.query.filter(
        AIUsageLog.user_id == user_id, AIUsageLog.created_at >= since
    ).count()


def apply_accepted_suggestions(base_text: str, suggestions: list[ResumeSuggestion]) -> str:
    """Build an optimized resume text preview by applying accepted suggestions."""
    updated = base_text or ""
    for s in suggestions:
        if s.status != "accepted":
            continue
        orig = (s.original_text or "").strip()
        sugg = (s.suggested_text or "").strip()
        if orig and orig in updated:
            updated = updated.replace(orig, sugg, 1)
        elif sugg and sugg not in updated:
            updated = f"{updated}\n\n[{s.section}]\n{sugg}".strip()
    return updated


@analysis_bp.route("/analysis/resume", methods=["POST"])
@role_required("student")
def start_resume_analysis():
    """Queue a background Gemini resume analysis job after verifying consent and quota."""
    if not has_active_consent(current_user.user_id, "ai_analysis"):
        return (
            jsonify(
                {
                    "error": "Explicit AI consent is required before analyzing your resume.",
                    "consent_required": True,
                }
            ),
            403,
        )

    daily_limit = current_app.config.get("AI_DAILY_LIMIT_PER_USER", 20)
    if _daily_ai_usage_count(current_user.user_id) >= daily_limit:
        return (
            jsonify(
                {
                    "error": f"Daily AI limit ({daily_limit} requests) reached. Please retry tomorrow.",
                    "status": "Quota Exceeded",
                }
            ),
            429,
        )

    data = request.get_json(silent=True) if request.is_json else request.form
    resume_id_raw = data.get("resume_id")
    try:
        resume_id = int(resume_id_raw)
    except (TypeError, ValueError):
        return jsonify({"error": "Valid resume_id is required."}), 400

    resume = Resume.query.filter_by(resume_id=resume_id, user_id=current_user.user_id).first()
    if not resume:
        return jsonify({"error": "Resume not found."}), 404

    job_id = enqueue_resume_analysis(
        current_user.user_id,
        resume.resume_id,
        session_personal_key=session.get("personal_gemini_key"),
    )
    return jsonify({"job_id": job_id, "status": "queued"}), 202


@analysis_bp.route("/jobs/status/<job_id>", methods=["GET"])
@login_required
def job_status(job_id: str):
    """Poll background AI job status (ownership-checked)."""
    try:
        payload = get_job_status(job_id, current_user.user_id)
        return jsonify(payload), 200
    except PermissionError:
        return jsonify({"error": "Forbidden"}), 403
    except LookupError:
        return jsonify({"error": "Job not found"}), 404


@analysis_bp.route("/jd-optimizer", methods=["GET"])
@role_required("student")
def jd_optimizer_page():
    """Render the JD-based resume optimizer & before/after comparison page."""
    resumes = (
        Resume.query.filter_by(user_id=current_user.user_id)
        .order_by(Resume.created_at.desc())
        .all()
    )
    report_id = request.args.get("report_id", type=int)
    report = None
    jd = None
    resume = None
    latest_analysis = None
    optimized_text = ""
    after_score = None

    if report_id:
        report = SkillGapReport.query.filter_by(
            report_id=report_id, user_id=current_user.user_id
        ).first()
        if report:
            jd = db.session.get(JobDescription, report.jd_id)
            resume = db.session.get(Resume, report.resume_id)
            if resume:
                latest_analysis = (
                    ResumeAnalysis.query.filter_by(
                        resume_id=resume.resume_id, analysis_type="jd_match"
                    )
                    .order_by(ResumeAnalysis.created_at.desc())
                    .first()
                )
                suggestions = latest_analysis.suggestions if latest_analysis else []
                optimized_text = apply_accepted_suggestions(resume.parsed_text or "", suggestions)
                if jd and any(s.status == "accepted" for s in suggestions):
                    confirmed = {
                        ss.skill.canonical_name
                        for ss in StudentSkill.query.filter_by(user_id=current_user.user_id).all()
                        if ss.skill
                    }
                    after_score = evaluate_resume_against_jd(
                        optimized_text, jd.description, confirmed_skill_names=confirmed
                    )

    return render_template(
        "analysis/jd_optimizer.html",
        resumes=resumes,
        report=report,
        jd=jd,
        resume=resume,
        analysis=latest_analysis,
        optimized_text=optimized_text,
        after_score=after_score,
        ai_consent=has_active_consent(current_user.user_id, "ai_analysis"),
    )


@analysis_bp.route("/analysis/jd-match", methods=["POST"])
@role_required("student")
def jd_match():
    """Compare a resume against a pasted/selected JD and optionally queue Gemini suggestions."""
    data = request.get_json(silent=True) if request.is_json else request.form
    resume_id_raw = data.get("resume_id")
    jd_text = (data.get("jd_text") or "").strip()
    role_title = (data.get("role") or "").strip()[:200] or "Target Role"

    if not jd_text:
        return jsonify({"error": "Job description text cannot be empty."}), 400

    try:
        resume_id = int(resume_id_raw)
    except (TypeError, ValueError):
        return jsonify({"error": "Valid resume_id is required."}), 400

    resume = Resume.query.filter_by(resume_id=resume_id, user_id=current_user.user_id).first()
    if not resume:
        return jsonify({"error": "Resume not found."}), 404

    if SkillMaster.query.count() == 0:
        seed_default_skills()

    confirmed = {
        ss.skill.canonical_name
        for ss in StudentSkill.query.filter_by(user_id=current_user.user_id).all()
        if ss.skill
    }
    student_has_degree = bool(
        current_user.student_profile and current_user.student_profile.degree
    )
    eval_result = evaluate_resume_against_jd(
        resume.parsed_text or "",
        jd_text,
        confirmed_skill_names=confirmed,
        student_has_degree=student_has_degree,
    )

    jd_record = JobDescription(role=role_title, description=jd_text, source="pasted")
    db.session.add(jd_record)
    db.session.flush()

    for req_s in eval_result["matched_required"] + eval_result["not_found_required"]:
        db.session.add(
            JobSkill(jd_id=jd_record.jd_id, skill_id=req_s["skill_id"], importance="required")
        )
    for pref_s in eval_result["matched_preferred"] + eval_result["not_found_preferred"]:
        if not JobSkill.query.filter_by(jd_id=jd_record.jd_id, skill_id=pref_s["skill_id"]).first():
            db.session.add(
                JobSkill(jd_id=jd_record.jd_id, skill_id=pref_s["skill_id"], importance="preferred")
            )

    gaps_payload = {
        "matched_required": eval_result["matched_required"],
        "not_found_required": eval_result["not_found_required"],
        "matched_preferred": eval_result["matched_preferred"],
        "not_found_preferred": eval_result["not_found_preferred"],
    }
    report = SkillGapReport(
        user_id=current_user.user_id,
        resume_id=resume.resume_id,
        jd_id=jd_record.jd_id,
        match_score=eval_result["total_score"],
        score_breakdown_json=eval_result,
        gaps_json=gaps_payload,
    )
    db.session.add(report)
    db.session.commit()

    ai_job_id = None
    if (
        has_active_consent(current_user.user_id, "ai_analysis")
        and (current_app.config.get("GEMINI_API_KEY") or session.get("personal_gemini_key"))
        and _daily_ai_usage_count(current_user.user_id)
        < current_app.config.get("AI_DAILY_LIMIT_PER_USER", 20)
    ):
        ai_job_id = enqueue_resume_analysis(
            current_user.user_id,
            resume.resume_id,
            jd_text=jd_text,
            session_personal_key=session.get("personal_gemini_key"),
        )

    return (
        jsonify(
            {
                "report_id": report.report_id,
                "jd_id": jd_record.jd_id,
                "match_score": eval_result["total_score"],
                "band": eval_result["band"],
                "breakdown": eval_result,
                "job_id": ai_job_id,
            }
        ),
        200,
    )


@analysis_bp.route("/suggestions/<int:suggestion_id>/<string:decision>", methods=["POST"])
@role_required("student")
def decide_suggestion(suggestion_id: int, decision: str):
    """Accept or reject an individual AI suggestion (ownership-checked)."""
    if decision not in ("accept", "reject"):
        return jsonify({"error": "Invalid decision."}), 400

    suggestion = db.session.get(ResumeSuggestion, suggestion_id)
    if not suggestion or suggestion.analysis.resume.user_id != current_user.user_id:
        return jsonify({"error": "Suggestion not found."}), 404

    suggestion.status = "accepted" if decision == "accept" else "rejected"
    suggestion.decided_at = utcnow()
    db.session.commit()

    optimized = apply_accepted_suggestions(
        suggestion.analysis.resume.parsed_text or "",
        suggestion.analysis.suggestions,
    )
    return jsonify(
        {
            "suggestion_id": suggestion.suggestion_id,
            "status": suggestion.status,
            "optimized_text": optimized,
        }
    ), 200
