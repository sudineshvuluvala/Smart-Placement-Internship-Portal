from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user
from app.extensions import db
from app.models.jobs import JobDescription
from app.models.learning import InterviewSession
from app.models.resumes import CoverLetter, Resume
from app.services.gemini_service import (
    evaluate_interview_answer,
    generate_cover_letter_draft,
    generate_interview_questions,
)
from app.services.security import has_active_consent, role_required
from app.tasks.ai_tasks import _resolve_user_ai_key

interview_bp = Blueprint("interview", __name__)


@interview_bp.route("/cover-letter", methods=["GET", "POST"])
@role_required("student")
def cover_letter():
    """Generate a truthful cover-letter draft (must be approved before saving)."""
    resumes = Resume.query.filter_by(user_id=current_user.user_id).all()
    saved_letters = (
        CoverLetter.query.filter_by(user_id=current_user.user_id)
        .order_by(CoverLetter.created_at.desc())
        .all()
    )
    draft = None
    jd_id = None
    role_title = ""

    if request.method == "POST":
        if not has_active_consent(current_user.user_id, "ai_analysis"):
            flash("Please grant AI consent before generating a cover letter.", "warning")
            return redirect(url_for("student.consent")), 403

        resume_id = request.form.get("resume_id", type=int)
        role_title = (request.form.get("role") or "Target Role").strip()[:200]
        jd_text = (request.form.get("jd_text") or "").strip()

        resume = Resume.query.filter_by(
            resume_id=resume_id, user_id=current_user.user_id
        ).first()
        if not resume or not jd_text:
            flash("Please select a resume and provide a job description.", "danger")
            return render_template(
                "interview/cover_letter.html",
                resumes=resumes,
                saved_letters=saved_letters,
                draft=None,
            ), 400

        jd_row = JobDescription(role=role_title, description=jd_text, source="pasted")
        db.session.add(jd_row)
        db.session.commit()
        jd_id = jd_row.jd_id

        _, api_key = _resolve_user_ai_key(
            current_user.user_id, session_personal_key=session.get("personal_gemini_key")
        )
        model_name = current_app.config.get("GEMINI_MODEL", "")
        draft = generate_cover_letter_draft(
            resume_text=resume.parsed_text or "",
            jd_text=jd_text,
            role=role_title,
            student_name=current_user.name,
            api_key=api_key,
            model_name=model_name,
        )

    return render_template(
        "interview/cover_letter.html",
        resumes=resumes,
        saved_letters=saved_letters,
        draft=draft,
        jd_id=jd_id,
        role_title=role_title,
    )


@interview_bp.route("/cover-letter/save", methods=["POST"])
@role_required("student")
def save_cover_letter():
    """Save a student-approved cover letter."""
    jd_id = request.form.get("jd_id", type=int)
    content = (request.form.get("content") or "").strip()
    if not jd_id or not content:
        flash("Cover letter content and JD reference are required.", "danger")
        return redirect(url_for("interview.cover_letter")), 400

    db.session.add(
        CoverLetter(user_id=current_user.user_id, jd_id=jd_id, content=content)
    )
    db.session.commit()
    flash("Cover letter approved and saved.", "success")
    return redirect(url_for("interview.cover_letter"))


@interview_bp.route("/interview", methods=["GET"])
@role_required("student")
def interview_page():
    """Render mock interview practice page."""
    sessions = (
        InterviewSession.query.filter_by(user_id=current_user.user_id)
        .order_by(InterviewSession.created_at.desc())
        .all()
    )
    return render_template("interview/practice.html", sessions=sessions)


@interview_bp.route("/interview/start", methods=["POST"])
@role_required("student")
def start_interview():
    """Create a mock interview session with role-specific questions from a JD."""
    data = request.get_json(silent=True) if request.is_json else request.form
    role_title = (data.get("role") or "Software Intern").strip()[:200]
    jd_text = (data.get("jd_text") or "").strip()
    if not jd_text:
        return jsonify({"error": "Job description text is required."}), 400

    jd_row = JobDescription(role=role_title, description=jd_text, source="pasted")
    db.session.add(jd_row)
    db.session.flush()

    api_key = ""
    if has_active_consent(current_user.user_id, "ai_analysis"):
        _, api_key = _resolve_user_ai_key(
            current_user.user_id, session_personal_key=session.get("personal_gemini_key")
        )
    questions = generate_interview_questions(
        jd_text, role_title, api_key=api_key, model_name=current_app.config.get("GEMINI_MODEL", "")
    )
    qa_list = [{"question": q, "answer": "", "feedback": None} for q in questions]

    sess = InterviewSession(
        user_id=current_user.user_id,
        jd_id=jd_row.jd_id,
        qa_json=qa_list,
        feedback_json={},
    )
    db.session.add(sess)
    db.session.commit()
    if request.is_json:
        return jsonify({"session_id": sess.session_id, "questions": questions}), 201
    return redirect(url_for("interview.interview_page"))


@interview_bp.route("/interview/answer", methods=["POST"])
@role_required("student")
def answer_interview():
    """Submit an answer for a mock interview question and receive advisory feedback."""
    data = request.get_json(silent=True) if request.is_json else request.form
    session_id = data.get("session_id")
    q_index = data.get("question_index", 0)
    answer = (data.get("answer") or "").strip()

    try:
        session_id = int(session_id)
        q_index = int(q_index)
    except (TypeError, ValueError):
        return jsonify({"error": "Valid session_id and question_index required."}), 400

    sess = db.session.get(InterviewSession, session_id)
    if not sess or sess.user_id != current_user.user_id:
        return jsonify({"error": "Interview session not found."}), 404
    if not answer:
        return jsonify({"error": "Answer cannot be empty."}), 400

    qa_list = list(sess.qa_json or [])
    if q_index < 0 or q_index >= len(qa_list):
        return jsonify({"error": "Invalid question index."}), 400

    jd_row = db.session.get(JobDescription, sess.jd_id)
    api_key = ""
    if has_active_consent(current_user.user_id, "ai_analysis"):
        _, api_key = _resolve_user_ai_key(
            current_user.user_id, session_personal_key=session.get("personal_gemini_key")
        )
    fb = evaluate_interview_answer(
        qa_list[q_index]["question"],
        answer,
        jd_row.description if jd_row else "",
        api_key=api_key,
        model_name=current_app.config.get("GEMINI_MODEL", ""),
    )
    qa_list[q_index]["answer"] = answer
    qa_list[q_index]["feedback"] = fb
    sess.qa_json = qa_list
    db.session.commit()

    if request.is_json:
        return jsonify({"session_id": sess.session_id, "feedback": fb}), 200
    flash("Answer evaluated! See advisory feedback below.", "info")
    return redirect(url_for("interview.interview_page"))
