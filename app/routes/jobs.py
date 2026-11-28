from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from app.extensions import db
from app.models.base import utcnow
from app.models.identity import RecruiterProfile
from app.models.jobs import Application, ApplicationStatusHistory, Company, InternshipJob
from app.models.resumes import ATSCheck, Resume
from app.models.skills import SkillMaster, StudentSkill
from app.models.system import AuditLog, Notification
from app.services.eligibility import check_student_eligibility
from app.services.jd_matcher import evaluate_resume_against_jd, seed_default_skills
from app.services.notifier import send_email
from app.services.security import role_required

jobs_bp = Blueprint("jobs", __name__)


@jobs_bp.route("/interview-quiz", methods=["GET"])
@role_required("student")
def interview_quiz():
    """Simple built-in multiple-choice interview question practice (no AI key needed)."""
    return render_template("jobs/interview_quiz.html")

VALID_APPLICATION_STATUSES = (
    "Saved",
    "Applied",
    "Shortlisted",
    "Interview",
    "Selected",
    "Not Selected",
)


@jobs_bp.route("/opportunities", methods=["GET"])
@role_required("student")
def opportunities():
    """Browse and filter open placement/internship listings with eligibility badges."""
    q = (request.args.get("q") or "").strip().lower()
    job_type = (request.args.get("type") or "").strip().lower()
    location = (request.args.get("location") or "").strip().lower()
    eligible_only = request.args.get("eligible_only") == "1"

    jobs = (
        InternshipJob.query.join(Company)
        .order_by(InternshipJob.status.desc(), InternshipJob.created_at.desc())
        .all()
    )

    profile = current_user.student_profile
    resumes = (
        Resume.query.filter_by(user_id=current_user.user_id)
        .order_by(Resume.updated_at.desc(), Resume.created_at.desc(), Resume.resume_id.desc())
        .all()
    )
    local_default_resume = next((r for r in resumes if r.source == "uploaded"), None)
    if not local_default_resume:
        local_default_resume = next((r for r in resumes if r.title == "Default Student Resume"), None)
    if not local_default_resume and resumes:
        local_default_resume = resumes[0]

    selected_resume_id = request.args.get("resume_id", type=int)
    active_resume = None
    if selected_resume_id:
        active_resume = next((r for r in resumes if r.resume_id == selected_resume_id), None)
    if not active_resume:
        active_resume = local_default_resume

    active_ats = None
    if active_resume:
        active_ats = (
            ATSCheck.query.filter_by(resume_id=active_resume.resume_id)
            .order_by(ATSCheck.created_at.desc())
            .first()
        )

    if SkillMaster.query.count() == 0:
        seed_default_skills()
    confirmed_skills = {
        ss.skill.canonical_name
        for ss in StudentSkill.query.filter_by(user_id=current_user.user_id).all()
        if ss.skill
    }
    existing_apps = {
        a.job_id: a
        for a in Application.query.filter_by(user_id=current_user.user_id).all()
    }

    items = []
    for job in jobs:
        if q and q not in job.title.lower() and q not in job.company.company_name.lower():
            continue
        if job_type and job.type.lower() != job_type:
            continue
        if location and location not in (job.location or "").lower():
            continue

        is_eligible, reasons = check_student_eligibility(profile, job)
        if eligible_only and not is_eligible:
            continue

        match_info = evaluate_resume_against_jd(
            active_resume.parsed_text if (active_resume and active_resume.parsed_text) else "",
            job.requirements or job.title or "",
            confirmed_skill_names=confirmed_skills,
            student_has_degree=bool(profile and profile.degree),
        )

        items.append(
            {
                "job": job,
                "eligible": is_eligible,
                "reasons": reasons,
                "application": existing_apps.get(job.job_id),
                "active_resume": active_resume,
                "match_score": match_info["total_score"],
                "match_band": match_info["band"],
                "matched_skills": [
                    s["canonical_name"]
                    for s in (match_info["matched_required"] + match_info["matched_preferred"])
                ],
                "missing_skills": [
                    s["canonical_name"]
                    for s in (match_info["not_found_required"] + match_info["not_found_preferred"])
                ],
            }
        )

    return render_template(
        "jobs/opportunities.html",
        items=items,
        resumes=resumes,
        active_resume=active_resume,
        local_default_resume=local_default_resume,
        active_ats=active_ats,
    )


@jobs_bp.route("/applications", methods=["GET", "POST"])
@role_required("student")
def applications():
    """List student's applications with status history, or save/apply to a job."""
    if request.method == "POST":
        data = request.get_json(silent=True) if request.is_json else request.form
        try:
            job_id = int(data.get("job_id"))
        except (TypeError, ValueError):
            return jsonify({"error": "Valid job_id is required."}), 400

        job = db.session.get(InternshipJob, job_id)
        if not job or job.status != "open":
            return jsonify({"error": "Opportunity not found or closed."}), 404

        existing = Application.query.filter_by(
            user_id=current_user.user_id, job_id=job.job_id
        ).first()
        if existing:
            msg = "You have already saved or applied to this opportunity."
            if request.is_json:
                return jsonify({"error": msg}), 409
            flash(msg, "warning")
            return redirect(url_for("jobs.opportunities"))

        action = (data.get("action") or "apply").strip().lower()
        target_status = "Saved" if action == "save" else "Applied"

        if target_status == "Applied":
            is_eligible, reasons = check_student_eligibility(current_user.student_profile, job)
            if not is_eligible:
                if request.is_json:
                    return jsonify({"error": "Not eligible to apply.", "reasons": reasons}), 400
                flash("Ineligible: " + " ".join(reasons), "danger")
                return redirect(url_for("jobs.opportunities"))

        resume_id = data.get("resume_id")
        resume_mode = (data.get("resume_mode") or "").strip().lower()
        resume_id_int = None

        if resume_mode == "default" or str(resume_id).strip().lower() == "default":
            # Take the student's uploaded local PDF resume as Default first, or fallback to their profile default
            local_res = (
                Resume.query.filter_by(user_id=current_user.user_id, source="uploaded")
                .order_by(Resume.updated_at.desc(), Resume.created_at.desc(), Resume.resume_id.desc())
                .first()
            )
            if local_res:
                resume_id_int = local_res.resume_id
            else:
                from app.services.pdf_generator import create_or_update_default_resume

                def_res = create_or_update_default_resume(current_user)
                resume_id_int = def_res.resume_id
        elif resume_id:
            try:
                rid = int(resume_id)
                res = Resume.query.filter_by(resume_id=rid, user_id=current_user.user_id).first()
                if res:
                    resume_id_int = res.resume_id
            except (TypeError, ValueError):
                pass
        if resume_id_int is None:
            # Prefer uploaded local resume as the student's default
            local_res = (
                Resume.query.filter_by(user_id=current_user.user_id, source="uploaded")
                .order_by(Resume.updated_at.desc(), Resume.created_at.desc(), Resume.resume_id.desc())
                .first()
            )
            if local_res:
                resume_id_int = local_res.resume_id
            else:
                latest_res = (
                    Resume.query.filter_by(user_id=current_user.user_id)
                    .order_by(Resume.created_at.desc())
                    .first()
                )
                if latest_res:
                    resume_id_int = latest_res.resume_id

        app_row = Application(
            user_id=current_user.user_id,
            job_id=job.job_id,
            resume_id=resume_id_int,
            status=target_status,
            applied_at=utcnow() if target_status == "Applied" else None,
        )
        db.session.add(app_row)
        db.session.flush()
        db.session.add(
            ApplicationStatusHistory(
                application_id=app_row.application_id,
                old_status=None,
                new_status=target_status,
                changed_by=current_user.user_id,
            )
        )

        # Notify company recruiters (in-app + email using student's email as sender/Reply-To) and log in audit_logs
        recruiters = RecruiterProfile.query.filter_by(company_id=job.company_id).all()
        for rp in recruiters:
            db.session.add(
                Notification(
                    user_id=rp.user_id,
                    type=f"new_applicant_{app_row.application_id}",
                    message=f"New applicant {current_user.name} ({current_user.email}) applied for '{job.title}'.",
                    channel="in_app",
                    sent_at=utcnow(),
                )
            )
            if target_status == "Applied" and rp.user and rp.user.email:
                email_subj = f"New Application for {job.title} from {current_user.name} ({current_user.email})"
                email_body = (
                    f"From Student: {current_user.name} <{current_user.email}>\n"
                    f"Applied Role: {job.title} ({job.company.company_name})\n"
                    f"------------------------------------------------------------\n\n"
                    f"Hello {rp.user.name},\n\n"
                    f"I have applied for the {job.title} opening at {job.company.company_name} through the Placement Portal.\n"
                    f"Student Email: {current_user.email}\n\n"
                    f"You can reply directly to this email ({current_user.email}) or review my resume and skill match on your Recruiter Dashboard."
                )
                send_email(
                    rp.user.email,
                    email_subj,
                    email_body,
                    reply_to=current_user.email,
                    sender_name=current_user.name,
                    sender_email=current_user.email,
                )
        db.session.add(
            AuditLog(
                actor_id=current_user.user_id,
                action="student_application",
                entity="applications",
                entity_id=app_row.application_id,
                details=f"{current_user.email} {target_status} for {job.title} ({job.company.company_name})",
            )
        )
        db.session.commit()

        if request.is_json:
            return jsonify({"application_id": app_row.application_id, "status": app_row.status}), 201
        flash(f"Application {target_status.lower()} successfully.", "success")
        return redirect(url_for("jobs.applications"))

    my_apps = (
        Application.query.filter_by(user_id=current_user.user_id)
        .order_by(Application.created_at.desc())
        .all()
    )
    return render_template("jobs/applications.html", applications=my_apps)


@jobs_bp.route("/applications/<int:application_id>/status", methods=["PATCH", "POST"])
@role_required("student", "admin", "recruiter")
def update_application_status(application_id: int):
    """Update application status and record an entry in application_status_history."""
    app_row = db.session.get(Application, application_id)
    if not app_row:
        return jsonify({"error": "Application not found."}), 404

    data = request.get_json(silent=True) if request.is_json else request.form
    new_status = (data.get("status") or "").strip()
    if new_status not in VALID_APPLICATION_STATUSES:
        return jsonify({"error": "Invalid application status."}), 400

    # Access control by role
    if current_user.role == "student":
        if app_row.user_id != current_user.user_id:
            return jsonify({"error": "Forbidden"}), 403
        if not (app_row.status == "Saved" and new_status == "Applied"):
            return jsonify({"error": "Students can only submit a Saved application."}), 403
        is_eligible, reasons = check_student_eligibility(current_user.student_profile, app_row.job)
        if not is_eligible:
            return jsonify({"error": "Ineligible to apply.", "reasons": reasons}), 400
        app_row.applied_at = utcnow()
    elif current_user.role == "recruiter":
        rec_prof = current_user.recruiter_profile
        if not rec_prof or rec_prof.company_id != app_row.job.company_id:
            return jsonify({"error": "Forbidden"}), 403

    old_status = app_row.status
    app_row.status = new_status
    db.session.add(
        ApplicationStatusHistory(
            application_id=app_row.application_id,
            old_status=old_status,
            new_status=new_status,
            changed_by=current_user.user_id,
        )
    )
    db.session.flush()
    if new_status == "Selected":
        from app.routes.recruiter import auto_close_job_if_filled

        auto_close_job_if_filled(app_row.job, actor_id=current_user.user_id)
    db.session.commit()

    if request.is_json or request.method == "PATCH":
        return jsonify(
            {
                "application_id": app_row.application_id,
                "old_status": old_status,
                "new_status": new_status,
            }
        ), 200
    flash(f"Status updated to {new_status}.", "success")
    return redirect(request.referrer or url_for("main.dashboard"))


@jobs_bp.route("/applications/<int:application_id>/send-mail", methods=["POST"])
@role_required("student")
def student_send_recruiter_mail(application_id: int):
    """Allow a student to send an email to the recruiter(s) of the job they applied to, using the student's email."""
    app_row = db.session.get(Application, application_id)
    if not app_row or app_row.user_id != current_user.user_id:
        return jsonify({"error": "Application not found."}), 404

    data = request.get_json(silent=True) if request.is_json else request.form
    subject = (data.get("subject") or "").strip()[:200]
    message = (data.get("message") or "").strip()

    company_name = app_row.job.company.company_name
    if not subject:
        subject = f"Regarding my application for {app_row.job.title} - {current_user.name}"
    if not message:
        message = (
            f"Hello Recruiter,\n\n"
            f"I am writing regarding my application for {app_row.job.title} at {company_name}. "
            f"Please let me know if you need any additional information."
        )

    recruiters = RecruiterProfile.query.filter_by(company_id=app_row.job.company_id).all()
    recipient_emails = [rp.user.email for rp in recruiters if rp.user and rp.user.email]
    comp_email = getattr(app_row.job.company, "contact_email", None)
    if comp_email and comp_email not in recipient_emails:
        recipient_emails.append(comp_email)

    full_body = (
        f"From Student: {current_user.name} <{current_user.email}>\n"
        f"Regarding Role: {app_row.job.title} ({company_name})\n"
        f"Application Status: {app_row.status}\n"
        f"------------------------------------------------------------\n\n"
        f"{message}\n\n"
        f"------------------------------------------------------------\n"
        f"Reply directly to this email to contact {current_user.name} at {current_user.email}."
    )

    for rec_email in recipient_emails:
        send_email(
            rec_email,
            subject,
            full_body,
            reply_to=current_user.email,
            sender_name=current_user.name,
            sender_email=current_user.email,
        )

    for rp in recruiters:
        db.session.add(
            Notification(
                user_id=rp.user_id,
                type=f"student_mail_app_{app_row.application_id}",
                message=f"[From Student {current_user.name} <{current_user.email}> - {app_row.job.title}] {subject}: {message}",
                channel="email",
                sent_at=utcnow(),
            )
        )

    db.session.add(
        AuditLog(
            actor_id=current_user.user_id,
            action="student_email_recruiter",
            entity="applications",
            entity_id=app_row.application_id,
            details=f"Student {current_user.email} sent mail to recruiter(s) ({', '.join(recipient_emails) or 'company'}) for {app_row.job.title}",
        )
    )
    db.session.commit()

    if request.is_json:
        return jsonify({"status": "sent", "recipients": recipient_emails}), 200
    flash(
        f"Email sent from your address ({current_user.email}) to the recruiter for {app_row.job.title}.",
        "success",
    )
    return redirect(url_for("jobs.applications"))
