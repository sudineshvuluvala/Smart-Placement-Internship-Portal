from decimal import Decimal, InvalidOperation
import urllib.request
from urllib.parse import urlparse
from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from app.extensions import db
from app.models.base import utcnow
from app.models.identity import ConsentLog, StudentProfile
from app.models.skills import EvidenceItem, SkillMaster, StudentSkill
from app.models.system import Notification
from app.services.security import has_active_consent, role_required

student_bp = Blueprint("student", __name__)


def _serialize_profile(profile: StudentProfile) -> dict:
    return {
        "college": profile.college or "",
        "degree": profile.degree or "",
        "branch": profile.branch or "",
        "graduation_year": profile.graduation_year,
        "cgpa": float(profile.cgpa) if profile.cgpa is not None else None,
        "backlogs": profile.backlogs,
        "phone": profile.phone or "",
        "linkedin_url": profile.linkedin_url or "",
        "github_url": profile.github_url or "",
        "portfolio_url": profile.portfolio_url or "",
        "interests": profile.interests or "",
        "completion_percentage": profile.completion_percentage(),
    }


@student_bp.route("/student/dashboard")
@role_required("student")
def dashboard():
    """Student home dashboard."""
    profile = current_user.student_profile
    if not profile:
        profile = StudentProfile(user_id=current_user.user_id)
        db.session.add(profile)
        db.session.commit()

    ai_consent = has_active_consent(current_user.user_id, "ai_analysis")
    return render_template(
        "student/dashboard.html",
        profile=profile,
        completion=profile.completion_percentage(),
        ai_consent=ai_consent,
    )


@student_bp.route("/profile", methods=["GET", "PUT", "POST"])
@role_required("student")
def profile():
    """View and update the student's academic and career profile."""
    prof = current_user.student_profile
    if not prof:
        prof = StudentProfile(user_id=current_user.user_id)
        db.session.add(prof)
        db.session.commit()

    wants_json = request.is_json or (
        request.accept_mimetypes.best == "application/json" and request.method == "GET"
    )

    if request.method == "GET":
        if wants_json:
            return jsonify({"profile": _serialize_profile(prof)}), 200
        return render_template("student/profile.html", profile=prof)

    data = request.get_json(silent=True) if request.is_json else request.form

    # Validate numeric fields
    cgpa_raw = (str(data.get("cgpa") or "")).strip()
    if cgpa_raw:
        try:
            cgpa_val = Decimal(cgpa_raw)
            if cgpa_val < Decimal("0.00") or cgpa_val > Decimal("10.00"):
                raise ValueError("CGPA out of range")
            prof.cgpa = cgpa_val
        except (InvalidOperation, ValueError):
            msg = "CGPA must be a number between 0.00 and 10.00."
            if request.is_json:
                return jsonify({"error": msg}), 400
            flash(msg, "danger")
            return render_template("student/profile.html", profile=prof), 400
    else:
        prof.cgpa = None

    backlogs_raw = (str(data.get("backlogs") if data.get("backlogs") is not None else "0")).strip()
    try:
        backlogs_val = int(backlogs_raw) if backlogs_raw else 0
        if backlogs_val < 0:
            raise ValueError("Negative backlogs")
        prof.backlogs = backlogs_val
    except ValueError:
        msg = "Backlogs must be a non-negative integer."
        if request.is_json:
            return jsonify({"error": msg}), 400
        flash(msg, "danger")
        return render_template("student/profile.html", profile=prof), 400

    grad_year_raw = (str(data.get("graduation_year") or "")).strip()
    if grad_year_raw:
        try:
            grad_year_val = int(grad_year_raw)
            if grad_year_val < 2000 or grad_year_val > 2100:
                raise ValueError("Invalid graduation year")
            prof.graduation_year = grad_year_val
        except ValueError:
            msg = "Graduation year must be a valid 4-digit year."
            if request.is_json:
                return jsonify({"error": msg}), 400
            flash(msg, "danger")
            return render_template("student/profile.html", profile=prof), 400
    else:
        prof.graduation_year = None

    prof.college = (data.get("college") or "").strip()[:200] or None
    prof.degree = (data.get("degree") or "").strip()[:100] or None
    prof.branch = (data.get("branch") or "").strip()[:100] or None
    prof.phone = (data.get("phone") or "").strip()[:30] or None
    prof.linkedin_url = (data.get("linkedin_url") or "").strip()[:255] or None
    prof.github_url = (data.get("github_url") or "").strip()[:255] or None
    prof.portfolio_url = (data.get("portfolio_url") or "").strip()[:255] or None
    prof.interests = (data.get("interests") or "").strip() or None

    db.session.commit()

    resume_option = (data.get("resume_option") or "").strip().lower()
    if resume_option in ("use_default", "create_new"):
        from app.services.pdf_generator import create_or_update_default_resume

        default_res = create_or_update_default_resume(current_user)
        if request.is_json:
            return jsonify(
                {
                    "status": "updated",
                    "profile": _serialize_profile(prof),
                    "default_resume_id": default_res.resume_id,
                }
            ), 200
        if resume_option == "use_default":
            flash("Profile saved and Default Student Resume generated from your details!", "success")
            return redirect(url_for("resume.builder", resume_id=default_res.resume_id))
        flash("Profile saved! Start creating your new custom resume in the Resume Builder.", "success")
        return redirect(url_for("resume.builder", mode="new"))

    if request.is_json:
        return jsonify({"status": "updated", "profile": _serialize_profile(prof)}), 200

    flash("Profile updated successfully.", "success")
    return redirect(url_for("student.profile"))


@student_bp.route("/consent", methods=["GET", "POST"])
@login_required
def consent():
    """View, grant, or withdraw explicit AI processing consent (DPDP Act 2023)."""
    purpose = "ai_analysis"
    if request.method == "POST":
        data = request.get_json(silent=True) if request.is_json else request.form
        action = (data.get("action") or "").strip().lower()
        if action not in ("grant", "withdraw"):
            if request.is_json:
                return jsonify({"error": "Invalid consent action."}), 400
            flash("Invalid consent action.", "danger")
            return redirect(url_for("student.consent")), 400

        granted = action == "grant"
        entry = ConsentLog(
            user_id=current_user.user_id,
            purpose=purpose,
            policy_version=current_app.config["PRIVACY_POLICY_VERSION"],
            granted=granted,
        )
        db.session.add(entry)
        db.session.commit()

        if request.is_json:
            return jsonify({"status": "recorded", "granted": granted}), 200

        flash(
            "AI processing consent granted." if granted else "AI processing consent withdrawn.",
            "success" if granted else "warning",
        )
        return redirect(url_for("student.consent"))

    active = has_active_consent(current_user.user_id, purpose)
    history = (
        ConsentLog.query.filter_by(user_id=current_user.user_id, purpose=purpose)
        .order_by(ConsentLog.created_at.desc(), ConsentLog.consent_id.desc())
        .all()
    )
    return render_template("student/consent.html", active_consent=active, history=history)


@student_bp.route("/notifications", methods=["GET"])
@role_required("student")
def notifications():
    """View in-app deadline and application status notifications."""
    items = (
        Notification.query.filter_by(user_id=current_user.user_id)
        .order_by(Notification.created_at.desc())
        .all()
    )
    return render_template("student/notifications.html", notifications=items)


@student_bp.route("/notifications/<int:notification_id>/read", methods=["POST"])
@role_required("student")
def mark_notification_read(notification_id: int):
    """Mark a notification as read."""
    notif = Notification.query.filter_by(
        notification_id=notification_id, user_id=current_user.user_id
    ).first()
    if notif and notif.read_at is None:
        notif.read_at = utcnow()
        db.session.commit()
    return redirect(url_for("student.notifications"))


@student_bp.route("/evidence", methods=["GET", "POST"])
@role_required("student")
def evidence():
    """Manage projects, certificates, and links backing student skills."""
    if request.method == "POST":
        ev_type = (request.form.get("type") or "project").strip().lower()
        title = (request.form.get("title") or "").strip()[:200]
        url = (request.form.get("url") or "").strip()[:500] or None
        description = (request.form.get("description") or "").strip() or None
        skill_id = request.form.get("skill_id", type=int)

        if not title:
            flash("Evidence title is required.", "danger")
            return redirect(url_for("student.evidence")), 400

        item = EvidenceItem(
            user_id=current_user.user_id,
            type=ev_type if ev_type in ("project", "certificate", "link") else "project",
            title=title,
            url=url,
            description=description,
        )
        db.session.add(item)
        db.session.flush()

        if skill_id:
            ss = StudentSkill.query.filter_by(
                user_id=current_user.user_id, skill_id=skill_id
            ).first()
            if ss:
                ss.evidence_id = item.evidence_id
            else:
                db.session.add(
                    StudentSkill(
                        user_id=current_user.user_id,
                        skill_id=skill_id,
                        source="confirmed",
                        evidence_id=item.evidence_id,
                    )
                )
        db.session.commit()
        flash("Evidence item saved and linked.", "success")
        return redirect(url_for("student.evidence"))

    items = (
        EvidenceItem.query.filter_by(user_id=current_user.user_id)
        .order_by(EvidenceItem.created_at.desc())
        .all()
    )
    skills = SkillMaster.query.order_by(SkillMaster.canonical_name.asc()).all()
    return render_template("student/evidence.html", items=items, skills=skills)


@student_bp.route("/evidence/<int:evidence_id>/check-link", methods=["POST"])
@role_required("student")
def check_evidence_link(evidence_id: int):
    """Verify an evidence URL responds over HTTP/HTTPS."""
    item = EvidenceItem.query.filter_by(
        evidence_id=evidence_id, user_id=current_user.user_id
    ).first()
    if not item or not item.url:
        return jsonify({"ok": False, "error": "URL not found."}), 404

    parsed = urlparse(item.url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return jsonify({"ok": False, "error": "Only http/https URLs are supported."}), 400

    try:
        req = urllib.request.Request(item.url, method="HEAD", headers={"User-Agent": "PlacementPortalLinkChecker/1.0"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            return jsonify({"ok": 200 <= resp.status < 400, "status_code": resp.status}), 200
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 200
