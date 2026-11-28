import os
import uuid
from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, send_file, session, url_for
from flask_login import current_user
from app.extensions import db
from app.models.base import utcnow
from app.models.resumes import ATSCheck, Resume, ResumeAnalysis, ResumeTemplate
from app.models.system import AIUsageLog
from app.services.ats_checker import run_ats_check
from app.services.gemini_service import (
    GeminiServiceError,
    analyze_resume_with_gemini,
    tailor_resume_for_jd,
)
from app.services.jd_matcher import extract_skills_from_text, seed_default_skills
from app.models.skills import SkillMaster
from app.services.pdf_generator import (
    build_default_resume_content,
    compose_plain_text,
    create_or_update_default_resume,
    generate_resume_pdf,
    seed_default_templates,
)
from app.tasks.ai_tasks import _resolve_user_ai_key
from app.services.resume_parser import (
    PDFValidationError,
    ScannedOrEmptyPDFError,
    detect_sections,
    extract_pdf_text_and_sections,
    validate_pdf_upload,
)
from app.services.security import has_active_consent, role_required

resume_bp = Blueprint("resume", __name__)


def _get_owned_resume(resume_id: int) -> Resume:
    resume = db.session.get(Resume, resume_id)
    if not resume or resume.user_id != current_user.user_id:
        abort(404)
    return resume


@resume_bp.route("/resumes", methods=["GET"])
@role_required("student")
def list_resumes():
    """List all resumes owned by the current student."""
    resumes = (
        Resume.query.filter_by(user_id=current_user.user_id)
        .order_by(Resume.created_at.desc())
        .all()
    )
    return render_template("resume/list.html", resumes=resumes)


@resume_bp.route("/resumes/upload", methods=["GET", "POST"])
@role_required("student")
def upload_resume():
    """Upload, validate, and parse a PDF resume stored outside the web root."""
    if request.method == "POST":
        title = (request.form.get("title") or "").strip()[:150] or "Uploaded Resume"
        file_storage = request.files.get("file")

        try:
            raw_bytes = validate_pdf_upload(
                file_storage, max_mb=current_app.config.get("MAX_UPLOAD_MB", 5)
            )
        except PDFValidationError as exc:
            flash(str(exc), "danger")
            return render_template("resume/upload.html"), 400

        random_name = f"{uuid.uuid4().hex}.pdf"
        save_path = os.path.join(current_app.config["UPLOAD_FOLDER"], random_name)
        with open(save_path, "wb") as f:
            f.write(raw_bytes)

        try:
            parsed_text, sections, _page_count = extract_pdf_text_and_sections(save_path)
        except (ScannedOrEmptyPDFError, PDFValidationError) as exc:
            if os.path.exists(save_path):
                os.remove(save_path)
            flash(str(exc), "warning")
            return render_template("resume/upload.html"), 400

        existing_count = Resume.query.filter_by(user_id=current_user.user_id).count()
        resume = Resume(
            user_id=current_user.user_id,
            title=title,
            source="uploaded",
            file_path=random_name,
            parsed_text=parsed_text,
            content_json=sections,
            version=existing_count + 1,
        )
        db.session.add(resume)
        db.session.flush()

        # Automatically run ATS check on the uploaded local PDF so the student sees their ATS score immediately
        ats_res = run_ats_check(parsed_text, pdf_path=save_path)
        ats_row = ATSCheck(
            resume_id=resume.resume_id,
            score=ats_res["score"],
            findings_json=ats_res["findings"],
        )
        db.session.add(ats_row)
        db.session.commit()

        flash(
            f"Local PDF resume uploaded, parsed, and set as your Default Local Resume! ATS Score: {ats_row.score}/100.",
            "success",
        )
        return redirect(url_for("resume.view_resume", resume_id=resume.resume_id))

    return render_template("resume/upload.html")


@resume_bp.route("/resumes/<int:resume_id>", methods=["GET", "POST"])
@role_required("student")
def view_resume(resume_id: int):
    """View/edit parsed resume text and view Gemini analysis feedback."""
    resume = _get_owned_resume(resume_id)

    if request.method == "POST":
        new_title = (request.form.get("title") or "").strip()[:150]
        new_text = (request.form.get("parsed_text") or "").strip()
        if not new_text:
            flash("Resume text cannot be empty.", "danger")
            return redirect(url_for("resume.view_resume", resume_id=resume.resume_id)), 400

        if new_title:
            resume.title = new_title
        resume.parsed_text = new_text
        resume.content_json = detect_sections(new_text)
        db.session.commit()
        flash("Extracted resume text updated.", "success")
        return redirect(url_for("resume.view_resume", resume_id=resume.resume_id))

    latest_analysis = (
        ResumeAnalysis.query.filter_by(resume_id=resume.resume_id)
        .order_by(ResumeAnalysis.created_at.desc())
        .first()
    )
    latest_ats = (
        ATSCheck.query.filter_by(resume_id=resume.resume_id)
        .order_by(ATSCheck.created_at.desc())
        .first()
    )
    ai_consent = has_active_consent(current_user.user_id, "ai_analysis")
    return render_template(
        "resume/detail.html",
        resume=resume,
        analysis=latest_analysis,
        ats_check=latest_ats,
        ai_consent=ai_consent,
    )


@resume_bp.route("/resumes/<int:resume_id>/ats-check", methods=["POST"])
@role_required("student")
def ats_check(resume_id: int):
    """Run ATS-friendliness guidance check on a resume."""
    resume = _get_owned_resume(resume_id)
    pdf_path = None
    if resume.file_path:
        base_dir = (
            current_app.config["GENERATED_RESUMES_FOLDER"]
            if resume.source == "built"
            else current_app.config["UPLOAD_FOLDER"]
        )
        pdf_path = os.path.join(base_dir, resume.file_path)

    result = run_ats_check(resume.parsed_text or "", pdf_path=pdf_path)
    check = ATSCheck(
        resume_id=resume.resume_id,
        score=result["score"],
        findings_json=result["findings"],
    )
    db.session.add(check)
    db.session.commit()
    flash(f"ATS-friendliness guidance score: {check.score}/100", "info")
    return redirect(url_for("resume.view_resume", resume_id=resume.resume_id))


@resume_bp.route("/resumes/<int:resume_id>/delete", methods=["POST"])
@role_required("student")
def delete_resume(resume_id: int):
    """Delete a resume, its stored PDF file, and all associated analyses (FR-17)."""
    resume = _get_owned_resume(resume_id)
    if resume.file_path:
        base_dir = (
            current_app.config["GENERATED_RESUMES_FOLDER"]
            if resume.source == "built"
            else current_app.config["UPLOAD_FOLDER"]
        )
        full_path = os.path.join(base_dir, resume.file_path)
        if os.path.exists(full_path):
            os.remove(full_path)

    db.session.delete(resume)
    db.session.commit()
    flash("Resume and associated analyses deleted.", "info")
    return redirect(url_for("resume.list_resumes"))


@resume_bp.route("/resume-templates", methods=["GET"])
def templates_picker():
    """Public & student template gallery matching the reference AI Resume Studio."""
    if ResumeTemplate.query.count() < 5:
        seed_default_templates()
    selected = (request.args.get("template") or "modern_sidebar").strip()
    return render_template("resume/templates_picker.html", selected_template=selected)


@resume_bp.route("/resumes/use-default", methods=["POST"])
@role_required("student")
def use_default_resume():
    """Select the student's latest uploaded local PDF resume as Default (or fallback to profile default if none uploaded)."""
    next_target = (request.form.get("next") or request.args.get("next") or "").strip()
    template_name = (request.form.get("template_name") or "modern_sidebar").strip()

    local_uploaded = (
        Resume.query.filter_by(user_id=current_user.user_id, source="uploaded")
        .order_by(Resume.updated_at.desc(), Resume.created_at.desc(), Resume.resume_id.desc())
        .first()
    )
    if local_uploaded:
        resume = local_uploaded
        # Touch updated_at so it becomes the active default resume across the portal
        resume.updated_at = utcnow()
        if not ATSCheck.query.filter_by(resume_id=resume.resume_id).first():
            pdf_path = (
                os.path.join(current_app.config["UPLOAD_FOLDER"], resume.file_path)
                if resume.file_path
                else None
            )
            ats_res = run_ats_check(resume.parsed_text or "", pdf_path=pdf_path)
            db.session.add(
                ATSCheck(
                    resume_id=resume.resume_id,
                    score=ats_res["score"],
                    findings_json=ats_res["findings"],
                )
            )
        db.session.commit()
    else:
        resume = create_or_update_default_resume(current_user, template_name=template_name)

    if request.is_json:
        return jsonify(
            {
                "resume_id": resume.resume_id,
                "title": resume.title,
                "source": resume.source,
                "content": resume.content_json,
            }
        ), 200

    if resume.source == "uploaded":
        flash(
            f"Using your uploaded local resume '{resume.title}' as your Default Resume!",
            "success",
        )
    else:
        flash(
            "Default Student Resume is ready! You can also upload a local PDF resume anytime to use as your default.",
            "success",
        )

    if next_target == "opportunities":
        return redirect(url_for("jobs.opportunities", resume_id=resume.resume_id))
    if next_target == "list":
        return redirect(url_for("resume.list_resumes"))
    if resume.source == "uploaded":
        return redirect(url_for("resume.view_resume", resume_id=resume.resume_id))
    return redirect(url_for("resume.builder", resume_id=resume.resume_id))


@resume_bp.route("/resumes/builder", methods=["GET", "POST"])
@resume_bp.route("/resumes/builder/<int:resume_id>", methods=["GET", "POST"])
@role_required("student")
def builder(resume_id: int | None = None):
    """Guided ATS-safe resume builder with live preview and version saving."""
    if ResumeTemplate.query.count() < 5:
        seed_default_templates()

    templates = ResumeTemplate.query.filter_by(active=True).all()
    existing = _get_owned_resume(resume_id) if resume_id is not None else None

    if request.method == "POST":
        title = (request.form.get("title") or "").strip()[:150]
        template_name = (request.form.get("template_name") or "classic").strip()
        save_as_new = request.form.get("save_as_new") == "1"

        content = {
            "template_name": template_name,
            "role_title": title,
            "full_name": (request.form.get("full_name") or "").strip(),
            "email": (request.form.get("email") or "").strip(),
            "phone": (request.form.get("phone") or "").strip(),
            "links": (request.form.get("links") or "").strip(),
            "summary": (request.form.get("summary") or "").strip(),
            "education": (request.form.get("education") or "").strip(),
            "skills": (request.form.get("skills") or "").strip(),
            "experience": (request.form.get("experience") or "").strip(),
            "projects": (request.form.get("projects") or "").strip(),
            "certificates": (request.form.get("certificates") or "").strip(),
        }

        missing = [
            label
            for field, label in (
                ("full_name", "Full Name"),
                ("email", "Email"),
                ("education", "Education"),
                ("skills", "Skills"),
            )
            if not content[field]
        ]
        if not title or missing:
            flash(
                f"Please fill in required fields: Title{', ' + ', '.join(missing) if missing else ''}.",
                "danger",
            )
            return (
                render_template(
                    "resume/builder.html",
                    templates=templates,
                    resume=existing,
                    content=content,
                    title=title,
                ),
                400,
            )

        plain_text = compose_plain_text(content)
        if existing and not save_as_new:
            existing.title = title
            existing.source = "built"
            existing.content_json = content
            existing.parsed_text = plain_text
            target = existing
        else:
            count = Resume.query.filter_by(user_id=current_user.user_id).count()
            target = Resume(
                user_id=current_user.user_id,
                title=title,
                source="built",
                content_json=content,
                parsed_text=plain_text,
                version=count + 1,
            )
            db.session.add(target)

        db.session.commit()
        if request.form.get("export_after_save") == "1":
            return redirect(url_for("resume.export_pdf", resume_id=target.resume_id))
        flash("Resume saved! You can export it as an ATS-safe PDF anytime.", "success")
        return redirect(url_for("resume.builder", resume_id=target.resume_id))

    prof = current_user.student_profile
    seen_links: list[str] = []
    for raw_url in (
        prof.linkedin_url if prof else "",
        prof.github_url if prof else "",
        prof.portfolio_url if prof else "",
    ):
        u = (raw_url or "").strip()
        if u and u.lower().rstrip("/") not in {x.lower().rstrip("/") for x in seen_links}:
            seen_links.append(u)
    default_links = " | ".join(seen_links)
    req_template = (request.args.get("template") or "").strip()
    if req_template == "modern":
        req_template = "modern_sidebar"

    mode = (request.args.get("mode") or "").strip().lower()
    local_uploaded = (
        Resume.query.filter_by(user_id=current_user.user_id, source="uploaded")
        .order_by(Resume.updated_at.desc(), Resume.created_at.desc(), Resume.resume_id.desc())
        .first()
    )
    default_content = build_default_resume_content(
        user=current_user,
        profile=prof,
        template_name=req_template or "modern_sidebar",
    )
    if local_uploaded and local_uploaded.content_json:
        loc_c = dict(local_uploaded.content_json)
        default_content = {
            "template_name": req_template or loc_c.get("template_name", "modern_sidebar"),
            "role_title": local_uploaded.title,
            "full_name": loc_c.get("full_name") or current_user.name,
            "email": loc_c.get("email") or current_user.email,
            "phone": loc_c.get("phone") or (prof.phone if prof else ""),
            "links": loc_c.get("links") or default_links,
            "summary": loc_c.get("summary") or loc_c.get("other") or default_content["summary"],
            "education": loc_c.get("education") or default_content["education"],
            "skills": loc_c.get("skills") or default_content["skills"],
            "experience": loc_c.get("experience") or default_content["experience"],
            "projects": loc_c.get("projects") or default_content["projects"],
            "certificates": loc_c.get("certificates") or default_content["certificates"],
        }

    if existing and existing.content_json:
        raw_c = dict(existing.content_json)
        # If this resume was uploaded from a local PDF and still has legacy raw/other sections, re-parse cleanly
        if existing.source == "uploaded" and existing.parsed_text and (
            "other" in raw_c or not raw_c.get("summary")
        ):
            re_detected = detect_sections(existing.parsed_text)
            for sec_k, sec_v in re_detected.items():
                if sec_v:
                    raw_c[sec_k] = sec_v
            raw_c.pop("other", None)
            existing.content_json = raw_c
            db.session.commit()

        content = {
            "template_name": req_template or raw_c.get("template_name", "modern_sidebar"),
            "full_name": raw_c.get("full_name") or current_user.name,
            "email": raw_c.get("email") or current_user.email,
            "phone": raw_c.get("phone") or (prof.phone if prof else ""),
            "links": raw_c.get("links") or default_links,
            "summary": raw_c.get("summary") or raw_c.get("other", ""),
            "education": raw_c.get("education", ""),
            "skills": raw_c.get("skills", ""),
            "experience": raw_c.get("experience", ""),
            "projects": raw_c.get("projects", ""),
            "certificates": raw_c.get("certificates", ""),
        }
        title = existing.title if existing.title.lower() != "resume" else "Cybersecurity & Python Developer"
        active_mode = "default" if existing.title == "Default Student Resume" else "edit"
    elif mode == "new":
        edu_default = ""
        if prof and (prof.degree or prof.college):
            edu_default = f"{prof.degree or ''} {prof.branch or ''} - {prof.college or ''} ({prof.graduation_year or ''}) | CGPA: {prof.cgpa or ''}".strip()
        content = {
            "template_name": req_template or "modern_sidebar",
            "full_name": current_user.name,
            "email": current_user.email,
            "phone": prof.phone if prof else "",
            "links": default_links,
            "summary": "",
            "education": edu_default,
            "skills": "",
            "experience": "",
            "projects": "",
            "certificates": "",
        }
        title = "Full Stack Web Developer"
        active_mode = "new"
    else:
        # Pre-populate with the student's Default Resume so they have a ready-to-use default immediately
        content = dict(default_content)
        title = "Default Student Resume" if mode == "default" else default_content.get("role_title", "Full Stack Web Developer")
        active_mode = "default"

    return render_template(
        "resume/builder.html",
        templates=templates,
        resume=existing,
        content=content,
        default_content=default_content,
        active_mode=active_mode,
        title=title,
    )


@resume_bp.route("/resumes/<int:resume_id>/pdf", methods=["GET"])
@role_required("student")
def export_pdf(resume_id: int):
    """Generate (if built) and download an ownership-checked PDF resume."""
    resume = _get_owned_resume(resume_id)

    if resume.source == "uploaded" and resume.file_path:
        full_path = os.path.join(current_app.config["UPLOAD_FOLDER"], resume.file_path)
        if not os.path.exists(full_path):
            abort(404)
        return send_file(full_path, as_attachment=True, download_name=f"{resume.title}.pdf")

    content = resume.content_json or {
        "full_name": current_user.name,
        "email": current_user.email,
        "summary": resume.parsed_text or "",
    }
    template_name = content.get("template_name", "classic")
    out_dir = current_app.config["GENERATED_RESUMES_FOLDER"]

    # Remove old generated file if regenerating
    if resume.file_path:
        old_path = os.path.join(out_dir, resume.file_path)
        if os.path.exists(old_path):
            os.remove(old_path)

    pdf_filename = generate_resume_pdf(content, out_dir, template_name=template_name)
    resume.file_path = pdf_filename
    db.session.commit()

    full_path = os.path.join(out_dir, pdf_filename)
    return send_file(full_path, as_attachment=True, download_name=f"{resume.title}.pdf")


@resume_bp.route("/resumes/builder/ats-ai-check", methods=["POST"])
@role_required("student")
def builder_ats_ai_check():
    """Run ATS-friendliness check + optional Gemini AI review directly from the builder."""
    from datetime import timedelta

    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    resume_id = data.get("resume_id")
    if not text:
        return jsonify({"error": "Resume content is empty."}), 400

    ats_result = run_ats_check(text)
    if resume_id:
        res = Resume.query.filter_by(resume_id=int(resume_id), user_id=current_user.user_id).first()
        if res:
            db.session.add(
                ATSCheck(resume_id=res.resume_id, score=ats_result["score"], findings_json=ats_result["findings"])
            )
            db.session.commit()

    if not has_active_consent(current_user.user_id, "ai_analysis"):
        return jsonify(
            {
                "ats": ats_result,
                "consent_required": True,
                "ai_status": "Consent Required",
                "ai_message": "Grant AI consent to include Gemini feedback.",
            }
        ), 200

    key_mode, api_key = _resolve_user_ai_key(
        current_user.user_id, session_personal_key=session.get("personal_gemini_key")
    )

    if key_mode == "application":
        since = utcnow() - timedelta(hours=24)
        used = AIUsageLog.query.filter(
            AIUsageLog.user_id == current_user.user_id,
            AIUsageLog.key_mode == "application",
            AIUsageLog.created_at >= since,
        ).count()
        daily_limit = current_app.config.get("AI_DAILY_LIMIT_PER_USER", 20)
        if used >= daily_limit:
            return jsonify(
                {
                    "ats": ats_result,
                    "quota_exceeded": True,
                    "key_mode": key_mode,
                    "ai_status": "Quota Exceeded",
                    "ai_message": "Application daily AI limit reached. Please add your personal Gemini API key to continue.",
                }
            ), 200

    try:
        ai_feedback, _ = analyze_resume_with_gemini(
            resume_text=text,
            api_key=api_key,
            model_name=current_app.config.get("GEMINI_MODEL", ""),
            prompt_version=current_app.config.get("PROMPT_VERSION", "1.0"),
        )
        db.session.add(
            AIUsageLog(
                user_id=current_user.user_id,
                feature="builder_ats_ai",
                key_mode=key_mode,
                status="Available",
            )
        )
        db.session.commit()
        return jsonify(
            {
                "ats": ats_result,
                "ai_status": "Available",
                "key_mode": key_mode,
                "ai_feedback": ai_feedback,
            }
        ), 200
    except GeminiServiceError as exc:
        db.session.add(
            AIUsageLog(
                user_id=current_user.user_id,
                feature="builder_ats_ai",
                key_mode=key_mode,
                status=exc.status_label,
            )
        )
        db.session.commit()
        return jsonify(
            {
                "ats": ats_result,
                "quota_exceeded": exc.status_label == "Quota Exceeded",
                "key_mode": key_mode,
                "ai_status": exc.status_label,
                "ai_message": exc.message,
            }
        ), 200


@resume_bp.route("/resumes/builder/tailor-jd", methods=["POST"])
@role_required("student")
def builder_tailor_jd():
    """Generate truthful JD-tailored summary, bullet, and extracted skills for the builder."""
    from datetime import timedelta

    if not has_active_consent(current_user.user_id, "ai_analysis"):
        return jsonify({"error": "Explicit AI consent is required.", "consent_required": True}), 403

    data = request.get_json(silent=True) or {}
    role = (data.get("role") or "Target Role").strip()[:200]
    jd_text = (data.get("jd_text") or "").strip()
    resume_text = (data.get("resume_text") or "").strip()
    if not jd_text:
        return jsonify({"error": "Job description text is required."}), 400

    key_mode, api_key = _resolve_user_ai_key(
        current_user.user_id, session_personal_key=session.get("personal_gemini_key")
    )
    if key_mode == "application":
        since = utcnow() - timedelta(hours=24)
        used = AIUsageLog.query.filter(
            AIUsageLog.user_id == current_user.user_id,
            AIUsageLog.key_mode == "application",
            AIUsageLog.created_at >= since,
        ).count()
        if used >= current_app.config.get("AI_DAILY_LIMIT_PER_USER", 20):
            return jsonify(
                {
                    "quota_exceeded": True,
                    "error": "Application daily AI limit reached. Add your personal Gemini API key to continue.",
                }
            ), 429

    if SkillMaster.query.count() == 0:
        seed_default_skills()
    jd_skills = list(extract_skills_from_text(jd_text).keys())

    try:
        tailored = tailor_resume_for_jd(
            resume_text=resume_text,
            jd_text=jd_text,
            role=role,
            api_key=api_key,
            model_name=current_app.config.get("GEMINI_MODEL", ""),
        )
        db.session.add(
            AIUsageLog(user_id=current_user.user_id, feature="builder_tailor_jd", key_mode=key_mode, status="Available")
        )
        db.session.commit()
        return jsonify(
            {
                "role": role,
                "tailored_summary": tailored["tailored_summary"],
                "suggested_project_bullet": tailored["suggested_project_bullet"],
                "extracted_skills": jd_skills,
            }
        ), 200
    except GeminiServiceError as exc:
        db.session.add(
            AIUsageLog(user_id=current_user.user_id, feature="builder_tailor_jd", key_mode=key_mode, status=exc.status_label)
        )
        db.session.commit()
        return jsonify(
            {
                "quota_exceeded": exc.status_label == "Quota Exceeded",
                "error": exc.message,
                "status": exc.status_label,
            }
        ), 429 if exc.status_label == "Quota Exceeded" else 400
