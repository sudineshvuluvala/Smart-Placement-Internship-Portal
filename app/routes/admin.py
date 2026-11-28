import csv
import io
from collections import Counter
from decimal import Decimal, InvalidOperation
from flask import Blueprint, Response, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from app.extensions import db
from app.models.identity import StudentProfile, User
from app.models.jobs import Application, ApplicationStatusHistory, Company, InternshipJob, JobDescription
from app.models.learning import LearningResource, SkillGapReport
from app.models.skills import SkillMaster
from app.models.system import AIUsageLog, AuditLog
from app.services.security import generate_raw_token, role_required

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _log_audit(action: str, entity: str, entity_id: int | None = None, details: str = "") -> None:
    db.session.add(
        AuditLog(
            actor_id=current_user.user_id,
            action=action,
            entity=entity,
            entity_id=entity_id,
            details=details,
        )
    )


@admin_bp.route("/dashboard")
@role_required("admin")
def dashboard():
    """Placement administrator dashboard overseeing the complete placement process."""
    recent_jobs = InternshipJob.query.order_by(InternshipJob.created_at.desc()).limit(10).all()
    recent_applications = Application.query.order_by(Application.created_at.desc()).limit(15).all()
    recent_audits = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(15).all()
    return render_template(
        "admin/dashboard.html",
        student_count=User.query.filter_by(role="student").count(),
        recruiter_count=User.query.filter_by(role="recruiter").count(),
        company_count=Company.query.count(),
        open_jobs_count=InternshipJob.query.filter_by(status="open").count(),
        application_count=Application.query.count(),
        recent_jobs=recent_jobs,
        recent_applications=recent_applications,
        recent_audits=recent_audits,
    )


@admin_bp.route("/companies", methods=["GET", "POST"])
@role_required("admin")
def manage_companies():
    """Create and list employer companies."""
    if request.method == "POST":
        name = " ".join((request.form.get("company_name") or "").split())[:200]
        website = (request.form.get("website") or "").strip()[:255] or None
        if website and not website.lower().startswith(("http://", "https://")):
            website = "https://" + website
        description = (request.form.get("description") or "").strip() or None
        if not name:
            flash("Company name is required.", "danger")
        elif Company.query.filter(db.func.lower(Company.company_name) == name.lower()).first():
            flash(f"Company '{name}' already exists (it may have been added by a recruiter).", "warning")
        else:
            comp = Company(company_name=name, website=website, description=description)
            db.session.add(comp)
            try:
                db.session.flush()
                _log_audit("create_company", "companies", comp.company_id, name)
                db.session.commit()
                flash(f"Company '{name}' added.", "success")
            except Exception:
                db.session.rollback()
                flash("Could not save the company. Please try again.", "danger")
        return redirect(url_for("admin.manage_companies"))

    companies = Company.query.order_by(Company.company_name.asc()).all()
    return render_template("admin/companies.html", companies=companies)


@admin_bp.route("/jobs", methods=["GET", "POST"])
@role_required("admin")
def manage_jobs():
    """Create, list, and close placement/internship listings."""
    if request.method == "POST":
        try:
            company_id = int(request.form.get("company_id"))
        except (TypeError, ValueError):
            flash("Select a valid company.", "danger")
            return redirect(url_for("admin.manage_jobs"))

        title = (request.form.get("title") or "").strip()[:200]
        job_type = (request.form.get("type") or "internship").strip().lower()
        location = (request.form.get("location") or "").strip()[:150] or None
        requirements = (request.form.get("requirements") or "").strip() or None
        min_cgpa = Decimal((request.form.get("min_cgpa") or "0").strip())
        max_backlogs = int((request.form.get("max_backlogs") or "0").strip())
        branches_raw = (request.form.get("allowed_branches") or "").strip()
        allowed_branches = [b.strip() for b in branches_raw.split(",") if b.strip()] if branches_raw else []
        grad_year_raw = (request.form.get("graduation_year") or "").strip()
        grad_year = int(grad_year_raw) if grad_year_raw else None

        if not title:
            flash("Job title is required.", "danger")
            return redirect(url_for("admin.manage_jobs"))

        job = InternshipJob(
            company_id=company_id,
            title=title,
            type=job_type,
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
        if requirements:
            db.session.add(
                JobDescription(job_id=job.job_id, role=title, description=requirements, source="portal")
            )
        _log_audit("create_job", "internships_jobs", job.job_id, title)
        db.session.commit()
        flash(f"Job '{title}' published.", "success")
        return redirect(url_for("admin.manage_jobs"))

    companies = Company.query.order_by(Company.company_name.asc()).all()
    jobs = InternshipJob.query.order_by(InternshipJob.created_at.desc()).all()
    return render_template("admin/jobs.html", companies=companies, jobs=jobs)


@admin_bp.route("/jobs/<int:job_id>/close", methods=["POST"])
@role_required("admin")
def close_job(job_id: int):
    """Close an active job listing."""
    job = db.session.get(InternshipJob, job_id)
    if job:
        job.status = "closed"
        _log_audit("close_job", "internships_jobs", job.job_id, job.title)
        db.session.commit()
        flash(f"Closed listing '{job.title}'.", "info")
    return redirect(url_for("admin.manage_jobs"))


@admin_bp.route("/resources", methods=["GET", "POST"])
@role_required("admin")
def manage_resources():
    """Manage curated learning resources."""
    if request.method == "POST":
        skill_id = request.form.get("skill_id", type=int)
        title = (request.form.get("title") or "").strip()[:200]
        provider = (request.form.get("provider") or "").strip()[:120]
        url = (request.form.get("resource_url") or "").strip()[:500]
        level = (request.form.get("level") or "beginner").strip()
        if skill_id and title and url:
            res = LearningResource(
                skill_id=skill_id, title=title, provider=provider, resource_url=url, level=level, active=True
            )
            db.session.add(res)
            db.session.flush()
            _log_audit("create_resource", "learning_resources", res.resource_id, title)
            db.session.commit()
            flash("Learning resource added.", "success")
        else:
            flash("Skill, title, and URL are required.", "danger")
        return redirect(url_for("admin.manage_resources"))

    skills = SkillMaster.query.order_by(SkillMaster.canonical_name.asc()).all()
    resources = LearningResource.query.order_by(LearningResource.resource_id.desc()).all()
    return render_template("admin/resources.html", skills=skills, resources=resources)


@admin_bp.route("/import/students", methods=["POST"])
@role_required("admin")
def import_students_csv():
    """Bulk import student accounts and profiles from CSV with validation report."""
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "CSV file is required."}), 400

    text = file.read().decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    imported = 0
    errors: list[dict] = []

    for row_num, row in enumerate(reader, start=2):
        name = (row.get("name") or "").strip()
        email = (row.get("email") or "").strip().lower()
        branch = (row.get("branch") or "").strip()
        cgpa_raw = (row.get("cgpa") or "").strip()
        grad_raw = (row.get("graduation_year") or "").strip()

        if not name or not email or "@" not in email:
            errors.append({"row": row_num, "error": "Missing or invalid name/email."})
            continue
        if User.query.filter_by(email=email).first():
            errors.append({"row": row_num, "error": f"Duplicate email '{email}'."})
            continue

        try:
            cgpa_val = Decimal(cgpa_raw) if cgpa_raw else None
            if cgpa_val is not None and (cgpa_val < 0 or cgpa_val > 10):
                raise ValueError("CGPA out of range")
            grad_val = int(grad_raw) if grad_raw else None
        except (InvalidOperation, ValueError):
            errors.append({"row": row_num, "error": "Invalid CGPA or graduation_year."})
            continue

        user = User(name=name, email=email, role="student", email_verified=True, is_active=True)
        user.set_password(generate_raw_token())
        db.session.add(user)
        db.session.flush()
        db.session.add(
            StudentProfile(
                user_id=user.user_id,
                branch=branch or None,
                cgpa=cgpa_val,
                graduation_year=grad_val,
                backlogs=int((row.get("backlogs") or "0").strip() or 0),
            )
        )
        imported += 1

    _log_audit("import_students_csv", "users", None, f"imported={imported}, errors={len(errors)}")
    db.session.commit()
    return jsonify({"imported": imported, "errors": errors}), 200


@admin_bp.route("/import/jobs", methods=["POST"])
@role_required("admin")
def import_jobs_csv():
    """Bulk import jobs from CSV with validation report."""
    file = request.files.get("file")
    if not file:
        return jsonify({"error": "CSV file is required."}), 400

    text = file.read().decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    imported = 0
    errors: list[dict] = []

    for row_num, row in enumerate(reader, start=2):
        company_name = (row.get("company_name") or "").strip()
        title = (row.get("title") or "").strip()
        if not company_name or not title:
            errors.append({"row": row_num, "error": "Missing company_name or title."})
            continue

        try:
            min_cgpa = Decimal((row.get("min_cgpa") or "0").strip() or "0")
            max_backlogs = int((row.get("max_backlogs") or "0").strip() or 0)
        except (InvalidOperation, ValueError):
            errors.append({"row": row_num, "error": "Invalid min_cgpa or max_backlogs."})
            continue

        comp = Company.query.filter_by(company_name=company_name).first()
        if not comp:
            comp = Company(company_name=company_name)
            db.session.add(comp)
            db.session.flush()

        branches = [b.strip() for b in (row.get("allowed_branches") or "").split(",") if b.strip()]
        db.session.add(
            InternshipJob(
                company_id=comp.company_id,
                title=title,
                type=(row.get("type") or "internship").strip().lower(),
                location=(row.get("location") or "").strip() or None,
                min_cgpa=min_cgpa,
                max_backlogs=max_backlogs,
                allowed_branches=branches,
                status="open",
            )
        )
        imported += 1

    _log_audit("import_jobs_csv", "internships_jobs", None, f"imported={imported}, errors={len(errors)}")
    db.session.commit()
    return jsonify({"imported": imported, "errors": errors}), 200


@admin_bp.route("/override-eligibility", methods=["POST"])
@role_required("admin")
def override_eligibility():
    """Allow admin to override eligibility for a special case and log in audit_logs."""
    data = request.get_json(silent=True) or request.form
    user_id = int(data.get("user_id"))
    job_id = int(data.get("job_id"))
    reason = (data.get("reason") or "Admin override").strip()

    existing = Application.query.filter_by(user_id=user_id, job_id=job_id).first()
    if existing:
        return jsonify({"error": "Application already exists."}), 409

    app_row = Application(user_id=user_id, job_id=job_id, status="Applied")
    db.session.add(app_row)
    db.session.flush()
    db.session.add(
        ApplicationStatusHistory(
            application_id=app_row.application_id,
            old_status=None,
            new_status="Applied",
            changed_by=current_user.user_id,
        )
    )
    _log_audit("eligibility_override", "applications", app_row.application_id, reason)
    db.session.commit()
    return jsonify({"application_id": app_row.application_id, "status": "Applied"}), 201


@admin_bp.route("/audit-logs", methods=["GET"])
@role_required("admin")
def view_audit_logs():
    """View administrative audit trail."""
    logs = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(100).all()
    return render_template("admin/audit_logs.html", logs=logs)


@admin_bp.route("/analytics", methods=["GET"])
@role_required("admin")
def analytics():
    """Render Chart.js analytics dashboard (or return JSON metrics)."""
    branch_counts: Counter[str] = Counter()
    funnel_counts: Counter[str] = Counter()
    for app_row in Application.query.all():
        funnel_counts[app_row.status] += 1
        prof = app_row.user.student_profile if app_row.user else None
        branch = (prof.branch if prof and prof.branch else "Unspecified")
        branch_counts[branch] += 1

    missing_skill_counts: Counter[str] = Counter()
    for rep in SkillGapReport.query.all():
        for item in (rep.gaps_json or {}).get("not_found_required", []):
            name = item.get("canonical_name")
            if name:
                missing_skill_counts[name] += 1

    ai_usage_count = AIUsageLog.query.count()
    metrics = {
        "branches": dict(branch_counts),
        "funnel": dict(funnel_counts),
        "top_missing_skills": dict(missing_skill_counts.most_common(8)),
        "ai_usage_count": ai_usage_count,
    }
    if request.accept_mimetypes.best == "application/json" and not request.accept_mimetypes.accept_html:
        return jsonify(metrics), 200
    return render_template("admin/analytics.html", metrics=metrics)


@admin_bp.route("/export", methods=["GET"])
@role_required("admin")
def export_report():
    """Export placement application summary as CSV or PDF."""
    fmt = (request.args.get("format") or "csv").strip().lower()
    apps = Application.query.order_by(Application.created_at.desc()).all()

    if fmt == "pdf":
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate

        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4)
        styles = getSampleStyleSheet()
        story = [Paragraph("Placement Applications Report", styles["Heading1"])]
        for a in apps:
            line = f"{a.user.name} ({a.user.email}) - {a.job.company.company_name} / {a.job.title} : {a.status}"
            story.append(Paragraph(line, styles["Normal"]))
        doc.build(story)
        buf.seek(0)
        return Response(
            buf.getvalue(),
            mimetype="application/pdf",
            headers={"Content-Disposition": "attachment; filename=placement_report.pdf"},
        )

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Application ID", "Student Name", "Email", "Company", "Role", "Status"])
    for a in apps:
        writer.writerow([a.application_id, a.user.name, a.user.email, a.job.company.company_name, a.job.title, a.status])
    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=placement_report.csv"},
    )
