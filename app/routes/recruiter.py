import os
import re
from decimal import Decimal, InvalidOperation
from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, send_file, url_for
from flask_login import current_user
from app.extensions import db
from app.models.base import utcnow
from app.models.identity import RecruiterProfile, User
from app.models.jobs import (
    Application,
    ApplicationStatusHistory,
    Company,
    InternshipJob,
    JobDescription,
)
from app.models.skills import SkillMaster, StudentSkill
from app.models.system import AuditLog, Notification
from app.services.jd_matcher import evaluate_resume_against_jd, seed_default_skills
from app.services.notifier import send_email
from app.services.pdf_generator import generate_resume_pdf
from app.services.security import role_required

recruiter_bp = Blueprint("recruiter", __name__, url_prefix="/recruiter")


def _ensure_recruiter_profile() -> RecruiterProfile:
    prof = current_user.recruiter_profile
    if not prof:
        prof = RecruiterProfile(user_id=current_user.user_id, designation="Recruiter")
        db.session.add(prof)
        db.session.commit()
    return prof


def _compute_applicant_match(app_row: Application) -> dict:
    """Compute resume-to-JD skill match for an application."""
    if SkillMaster.query.count() == 0:
        seed_default_skills()

    resume_text = app_row.resume.parsed_text if (app_row.resume and app_row.resume.parsed_text) else ""
    jd_text = app_row.job.requirements or app_row.job.title or ""
    confirmed = {
        ss.skill.canonical_name
        for ss in StudentSkill.query.filter_by(user_id=app_row.user_id).all()
        if ss.skill
    }
    student_prof = app_row.user.student_profile if app_row.user else None
    has_degree = bool(student_prof and student_prof.degree)
    return evaluate_resume_against_jd(
        resume_text,
        jd_text,
        confirmed_skill_names=confirmed,
        student_has_degree=has_degree,
    )


def _target_openings_for_job(job: InternshipJob) -> int:
    """Parse 'Openings: N' from job requirements if present; default to 1."""
    match = re.search(r"openings\s*:\s*(\d+)", job.requirements or "", re.I)
    if match:
        return max(1, int(match.group(1)))
    return 1


def auto_close_job_if_filled(job: InternshipJob, actor_id: int | None = None) -> bool:
    """Automatically mark job as closed when selected students reach target openings."""
    selected_count = Application.query.filter_by(job_id=job.job_id, status="Selected").count()
    target = _target_openings_for_job(job)
    if selected_count >= target and job.status != "closed":
        job.status = "closed"
        db.session.add(
            AuditLog(
                actor_id=actor_id,
                action="auto_close_job",
                entity="internships_jobs",
                entity_id=job.job_id,
                details=f"Auto-closed '{job.title}' ({selected_count}/{target} selected)",
            )
        )
        return True
    return False


@recruiter_bp.route("/dashboard", methods=["GET"])
@role_required("recruiter")
def dashboard():
    """Recruiter dashboard: post jobs, review applicants with skill match %, and email candidates."""
    prof = _ensure_recruiter_profile()
    company = prof.company
    jobs = []
    job_cards = []
    applicant_cards = []
    total_selected = 0

    if company:
        jobs = (
            InternshipJob.query.filter_by(company_id=company.company_id)
            .order_by(InternshipJob.created_at.desc())
            .all()
        )
        for j in jobs:
            app_cnt = Application.query.filter_by(job_id=j.job_id).count()
            sel_cnt = Application.query.filter_by(job_id=j.job_id, status="Selected").count()
            total_selected += sel_cnt
            job_cards.append(
                {
                    "job": j,
                    "applicant_count": app_cnt,
                    "selected_count": sel_cnt,
                    "target_openings": _target_openings_for_job(j),
                }
            )
        job_ids = [j.job_id for j in jobs]
        if job_ids:
            applications = (
                Application.query.filter(Application.job_id.in_(job_ids))
                .order_by(Application.created_at.desc())
                .all()
            )
            for app_row in applications:
                match_data = _compute_applicant_match(app_row)
                applicant_cards.append(
                    {
                        "app": app_row,
                        "student": app_row.user,
                        "profile": app_row.user.student_profile if app_row.user else None,
                        "job": app_row.job,
                        "resume": app_row.resume,
                        "match_score": match_data["total_score"],
                        "band": match_data["band"],
                        "matched_skills": [
                            s["canonical_name"]
                            for s in (match_data["matched_required"] + match_data["matched_preferred"])
                        ],
                        "missing_skills": [
                            s["canonical_name"]
                            for s in (match_data["not_found_required"] + match_data["not_found_preferred"])
                        ],
                    }
                )

    return render_template(
        "recruiter/dashboard.html",
        recruiter_profile=prof,
        company=company,
        jobs=jobs,
        job_cards=job_cards,
        applicant_cards=applicant_cards,
        total_selected=total_selected,
    )


@recruiter_bp.route("/jobs/<int:job_id>/status", methods=["POST"])
@role_required("recruiter", "admin")
def update_job_status(job_id: int):
    """Allow recruiter or admin to manually close or reopen a job listing."""
    job = db.session.get(InternshipJob, job_id)
    if not job:
        abort(404)
    if current_user.role == "recruiter":
        prof = current_user.recruiter_profile
        if not prof or prof.company_id != job.company_id:
            abort(403)

    data = request.get_json(silent=True) if request.is_json else request.form
    new_status = (data.get("status") or "closed").strip().lower()
    if new_status not in ("open", "closed"):
        new_status = "closed"
    job.status = new_status
    db.session.add(
        AuditLog(
            actor_id=current_user.user_id,
            action="recruiter_update_job_status",
            entity="internships_jobs",
            entity_id=job.job_id,
            details=f"Set '{job.title}' status to {new_status}",
        )
    )
    db.session.commit()
    if request.is_json:
        return jsonify({"job_id": job.job_id, "status": job.status}), 200
    flash(f"Job '{job.title}' status updated to {new_status.upper()}.", "info")
    return redirect(url_for("recruiter.dashboard"))


@recruiter_bp.route("/jobs", methods=["POST"])
@role_required("recruiter")
def post_job():
    """Allow a recruiter to post a job/internship for their company and notify students."""
    prof = _ensure_recruiter_profile()
    company = prof.company

    company_name = (request.form.get("company_name") or "").strip()[:200]
    if not company:
        if not company_name:
            flash("Please provide your Company Name.", "danger")
            return redirect(url_for("recruiter.dashboard")), 400
        company = Company.query.filter_by(company_name=company_name).first()
        if not company:
            company = Company(company_name=company_name)
            db.session.add(company)
            db.session.flush()
        prof.company_id = company.company_id

    title = (request.form.get("title") or "").strip()[:200]
    job_type = (request.form.get("type") or "internship").strip().lower()
    location = (request.form.get("location") or "").strip()[:150] or None
    requirements = (request.form.get("requirements") or "").strip()
    if not title or not requirements:
        flash("Job title and job description / required skills are required.", "danger")
        return redirect(url_for("recruiter.dashboard")), 400

    try:
        min_cgpa = Decimal((request.form.get("min_cgpa") or "0").strip() or "0")
        max_backlogs = int((request.form.get("max_backlogs") or "0").strip() or 0)
    except (InvalidOperation, ValueError):
        flash("Invalid minimum CGPA or maximum backlogs.", "danger")
        return redirect(url_for("recruiter.dashboard")), 400

    branches_raw = (request.form.get("allowed_branches") or "").strip()
    allowed_branches = [b.strip() for b in branches_raw.split(",") if b.strip()] if branches_raw else []
    grad_raw = (request.form.get("graduation_year") or "").strip()
    grad_year = int(grad_raw) if grad_raw.isdigit() else None

    job = InternshipJob(
        company_id=company.company_id,
        title=title,
        type=job_type if job_type in ("internship", "placement") else "internship",
        location=location,
        requirements=requirements,
        min_cgpa=min_cgpa,
        max_backlogs=max_backlogs,
        allowed_branches=allowed_branches,
        graduation_year=grad_year,
        status="open",
    )
    db.session.add(job)
    db.session.flush()

    db.session.add(
        JobDescription(job_id=job.job_id, role=title, description=requirements, source="portal")
    )

    # Notify all active students of the new job posting
    now = utcnow()
    students = User.query.filter_by(role="student", is_active=True).all()
    notif_msg = (
        f"New {job.type.title()} Posted: '{job.title}' at {company.company_name}. "
        f"Check your resume skill match and apply!"
    )
    for st in students:
        db.session.add(
            Notification(
                user_id=st.user_id,
                type=f"new_job_{job.job_id}",
                message=notif_msg,
                channel="in_app",
                sent_at=now,
            )
        )
        send_email(
            st.email,
            f"New Opportunity: {job.title} at {company.company_name}",
            f"{notif_msg}\n\nPosted by: {current_user.name} ({current_user.email})",
            reply_to=current_user.email,
            sender_name=f"{current_user.name} ({company.company_name})",
            sender_email=current_user.email,
        )

    db.session.add(
        AuditLog(
            actor_id=current_user.user_id,
            action="recruiter_post_job",
            entity="internships_jobs",
            entity_id=job.job_id,
            details=f"{company.company_name}: {job.title} (notified {len(students)} students)",
        )
    )
    db.session.commit()

    flash(f"Published '{job.title}' and notified {len(students)} student(s).", "success")
    return redirect(url_for("recruiter.dashboard"))


@recruiter_bp.route("/applications/<int:application_id>/resume", methods=["GET"])
@role_required("recruiter", "admin")
def view_applicant_resume(application_id: int):
    """Allow recruiter (for own company) or admin to download/view an applicant's resume PDF."""
    app_row = db.session.get(Application, application_id)
    if not app_row or not app_row.resume:
        abort(404)

    if current_user.role == "recruiter":
        prof = current_user.recruiter_profile
        if not prof or prof.company_id != app_row.job.company_id:
            abort(403)

    resume = app_row.resume
    if resume.source == "uploaded" and resume.file_path:
        full_path = os.path.join(current_app.config["UPLOAD_FOLDER"], resume.file_path)
        if os.path.exists(full_path):
            return send_file(full_path, as_attachment=True, download_name=f"{resume.title}.pdf")

    content = resume.content_json or {
        "full_name": app_row.user.name,
        "email": app_row.user.email,
        "summary": resume.parsed_text or "",
    }
    out_dir = current_app.config["GENERATED_RESUMES_FOLDER"]
    if not resume.file_path or not os.path.exists(os.path.join(out_dir, resume.file_path)):
        resume.file_path = generate_resume_pdf(
            content, out_dir, template_name=content.get("template_name", "classic")
        )
        db.session.commit()

    return send_file(
        os.path.join(out_dir, resume.file_path),
        as_attachment=True,
        download_name=f"{app_row.user.name}_{resume.title}.pdf",
    )


@recruiter_bp.route("/applications/<int:application_id>/send-mail", methods=["POST"])
@role_required("recruiter", "admin")
def send_applicant_mail(application_id: int):
    """Send an email + in-app notification to an applicant whose skills match the JD."""
    app_row = db.session.get(Application, application_id)
    if not app_row:
        return jsonify({"error": "Application not found."}), 404

    if current_user.role == "recruiter":
        prof = current_user.recruiter_profile
        if not prof or prof.company_id != app_row.job.company_id:
            return jsonify({"error": "Forbidden"}), 403

    data = request.get_json(silent=True) if request.is_json else request.form
    subject = (data.get("subject") or "").strip()[:200]
    message = (data.get("message") or "").strip()
    new_status = (data.get("new_status") or "").strip()

    company_name = app_row.job.company.company_name
    if not subject or not message:
        err = "Please write the email subject and message yourself before sending."
        if request.is_json:
            return jsonify({"error": err}), 400
        flash(err, "danger")
        return redirect(url_for("recruiter.dashboard"))

    interview_date = (data.get("interview_date") or "").strip()[:30]
    interview_time = (data.get("interview_time") or "").strip()[:30]
    interview_mode = (data.get("interview_mode") or "").strip()[:30]
    interview_location = (data.get("interview_location") or "").strip()[:300]
    schedule_lines = []
    if interview_date:
        schedule_lines.append(f"Date: {interview_date}")
    if interview_time:
        schedule_lines.append(f"Time: {interview_time}")
    if interview_mode:
        schedule_lines.append(f"Mode: {interview_mode}")
    if interview_location:
        schedule_lines.append(f"Venue / Meeting Link: {interview_location}")
    schedule_block = ""
    if schedule_lines:
        schedule_block = "Interview Schedule\n" + "\n".join(schedule_lines) + "\n\n"

    full_body = (
        f"From Recruiter: {current_user.name} <{current_user.email}> ({company_name})\n"
        f"Role: {app_row.job.title}\n"
        f"------------------------------------------------------------\n\n"
        f"{message}\n\n"
        f"{schedule_block}"
        f"------------------------------------------------------------\n"
        f"You can reply directly to this email ({current_user.email}) or from your Student Portal (My Applications)."
    )
    notif_text = message + (" | " + "; ".join(schedule_lines) if schedule_lines else "")
    send_email(
        app_row.user.email,
        subject,
        full_body,
        reply_to=current_user.email,
        sender_name=f"{current_user.name} ({company_name})",
        sender_email=current_user.email,
    )
    db.session.add(
        Notification(
            user_id=app_row.user_id,
            type=f"recruiter_mail_app_{app_row.application_id}",
            message=f"[From {current_user.name} <{current_user.email}> - {company_name}] {subject}: {notif_text}",
            channel="email",
            sent_at=utcnow(),
        )
    )

    if new_status in ("Shortlisted", "Interview", "Selected", "Not Selected") and new_status != app_row.status:
        old_st = app_row.status
        app_row.status = new_status
        db.session.add(
            ApplicationStatusHistory(
                application_id=app_row.application_id,
                old_status=old_st,
                new_status=new_status,
                changed_by=current_user.user_id,
            )
        )
        db.session.flush()
        if new_status == "Selected":
            auto_close_job_if_filled(app_row.job, actor_id=current_user.user_id)

    db.session.add(
        AuditLog(
            actor_id=current_user.user_id,
            action="recruiter_email_applicant",
            entity="applications",
            entity_id=app_row.application_id,
            details=f"Sent mail to {app_row.user.email} for {app_row.job.title} (status={app_row.status})",
        )
    )
    db.session.commit()

    if request.is_json:
        return jsonify({"status": "sent", "application_status": app_row.status}), 200
    flash(f"Email and notification sent to {app_row.user.name} ({app_row.user.email}).", "success")
    return redirect(url_for("recruiter.dashboard"))
