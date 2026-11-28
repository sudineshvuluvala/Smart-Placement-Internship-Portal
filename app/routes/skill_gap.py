from flask import Blueprint, abort, jsonify, render_template, request
from flask_login import current_user
from app.extensions import db
from app.models.base import utcnow
from app.models.jobs import JobDescription
from app.models.learning import LearningResource, SkillGapReport, StudentLearningProgress
from app.models.resumes import Resume
from app.models.skills import SkillMaster, StudentSkill
from app.services.jd_matcher import evaluate_resume_against_jd
from app.services.security import role_required
from app.services.skill_gap import (
    CATEGORY_LABELS,
    build_or_update_roadmap,
    group_gaps_by_category,
    plain_language_explanation,
)

skill_gap_bp = Blueprint("skill_gap", __name__)


@skill_gap_bp.route("/skill-gap", methods=["GET"])
@role_required("student")
def list_reports():
    """List all skill-gap reports generated for the current student."""
    reports = (
        SkillGapReport.query.filter_by(user_id=current_user.user_id)
        .order_by(SkillGapReport.created_at.desc())
        .all()
    )
    return render_template("skill_gap/list.html", reports=reports)


@skill_gap_bp.route("/skill-gap/<int:report_id>", methods=["GET"])
@role_required("student")
def view_report(report_id: int):
    """Display categorised skill gaps, plain-language score explanation, and 4-week roadmap."""
    report = db.session.get(SkillGapReport, report_id)
    if not report or report.user_id != current_user.user_id:
        abort(404)

    roadmap = report.roadmap or build_or_update_roadmap(report, weeks=4)
    grouped_gaps = group_gaps_by_category(report.gaps_json or {})
    explanation = plain_language_explanation(report.score_breakdown_json or {})
    jd = db.session.get(JobDescription, report.jd_id)

    progress_rows = StudentLearningProgress.query.filter_by(user_id=current_user.user_id).all()
    progress_map = {p.resource_id: p.status for p in progress_rows}

    if request.accept_mimetypes.best == "application/json" and not request.accept_mimetypes.accept_html:
        return jsonify(
            {
                "report_id": report.report_id,
                "match_score": float(report.match_score),
                "explanation": explanation,
                "grouped_gaps": grouped_gaps,
                "roadmap": roadmap.plan_json,
                "progress": progress_map,
            }
        ), 200

    return render_template(
        "skill_gap/report.html",
        report=report,
        jd=jd,
        grouped_gaps=grouped_gaps,
        category_labels=CATEGORY_LABELS,
        explanation=explanation,
        roadmap=roadmap,
        progress_map=progress_map,
    )


@skill_gap_bp.route("/skill-gap/<int:report_id>/confirm-skill", methods=["POST"])
@role_required("student")
def confirm_skill(report_id: int):
    """Confirm a student already has a skill and recalculate the report score."""
    report = db.session.get(SkillGapReport, report_id)
    if not report or report.user_id != current_user.user_id:
        return jsonify({"error": "Report not found."}), 404

    data = request.get_json(silent=True) if request.is_json else request.form
    try:
        skill_id = int(data.get("skill_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid skill_id is required."}), 400

    skill = db.session.get(SkillMaster, skill_id)
    if not skill:
        return jsonify({"error": "Skill not found."}), 404

    existing = StudentSkill.query.filter_by(
        user_id=current_user.user_id, skill_id=skill.skill_id
    ).first()
    if not existing:
        db.session.add(
            StudentSkill(
                user_id=current_user.user_id,
                skill_id=skill.skill_id,
                source="confirmed",
            )
        )
    else:
        existing.source = "confirmed"
    db.session.flush()

    resume = db.session.get(Resume, report.resume_id)
    jd = db.session.get(JobDescription, report.jd_id)
    confirmed = {
        ss.skill.canonical_name
        for ss in StudentSkill.query.filter_by(user_id=current_user.user_id).all()
        if ss.skill
    }
    student_has_degree = bool(
        current_user.student_profile and current_user.student_profile.degree
    )
    updated_eval = evaluate_resume_against_jd(
        resume.parsed_text or "",
        jd.description,
        confirmed_skill_names=confirmed,
        student_has_degree=student_has_degree,
    )

    report.match_score = updated_eval["total_score"]
    report.score_breakdown_json = updated_eval
    report.gaps_json = {
        "matched_required": updated_eval["matched_required"],
        "not_found_required": updated_eval["not_found_required"],
        "matched_preferred": updated_eval["matched_preferred"],
        "not_found_preferred": updated_eval["not_found_preferred"],
    }
    db.session.commit()
    build_or_update_roadmap(report, weeks=4)

    return jsonify(
        {
            "report_id": report.report_id,
            "confirmed_skill": skill.canonical_name,
            "new_match_score": float(report.match_score),
            "band": updated_eval["band"],
        }
    ), 200


@skill_gap_bp.route("/learning-progress/<int:resource_id>", methods=["POST"])
@role_required("student")
def update_learning_progress(resource_id: int):
    """Update student's learning progress for a curated resource."""
    resource = db.session.get(LearningResource, resource_id)
    if not resource:
        return jsonify({"error": "Resource not found."}), 404

    data = request.get_json(silent=True) if request.is_json else request.form
    status = (data.get("status") or "").strip().lower()
    if status not in ("not_started", "in_progress", "completed"):
        return jsonify({"error": "Invalid progress status."}), 400

    prog = StudentLearningProgress.query.filter_by(
        user_id=current_user.user_id, resource_id=resource_id
    ).first()
    if not prog:
        prog = StudentLearningProgress(
            user_id=current_user.user_id,
            resource_id=resource_id,
            status=status,
        )
        db.session.add(prog)
    else:
        prog.status = status

    if status == "in_progress" and prog.started_at is None:
        prog.started_at = utcnow()
    elif status == "completed":
        if prog.started_at is None:
            prog.started_at = utcnow()
        prog.completed_at = utcnow()

    db.session.commit()
    return jsonify({"resource_id": resource_id, "status": prog.status}), 200
