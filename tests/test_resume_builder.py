import os
from app.extensions import db
from app.models.identity import User
from app.models.resumes import Resume
from tests.conftest import extract_csrf, login_as


def test_resume_builder_validation_versions_and_pdf_export(app, client, student_user):
    login_as(client, "alice@example.edu", "StrongPass123!")
    page = client.get("/resumes/builder")
    assert page.status_code == 200
    csrf = extract_csrf(page.data)

    # Missing required fields (skills, education) rejected
    bad = client.post(
        "/resumes/builder",
        data={
            "csrf_token": csrf,
            "title": "Incomplete",
            "full_name": "Alice Student",
            "email": "alice@example.edu",
            "education": "",
            "skills": "",
        },
    )
    assert bad.status_code == 400

    # Valid save
    ok = client.post(
        "/resumes/builder",
        data={
            "csrf_token": csrf,
            "title": "SDE Intern v1",
            "template_name": "modern_clean",
            "full_name": "Alice Student",
            "email": "alice@example.edu",
            "education": "B.Tech CSE, 2027, CGPA 8.8",
            "skills": "Python, Flask, MySQL, Git",
            "projects": "Smart Placement Portal",
        },
        follow_redirects=True,
    )
    assert ok.status_code == 200
    resume = Resume.query.filter_by(user_id=student_user.user_id, source="built").first()
    assert resume is not None
    assert "Python" in resume.parsed_text

    # Save as new version
    v2 = client.post(
        f"/resumes/builder/{resume.resume_id}",
        data={
            "csrf_token": csrf,
            "title": "Data Intern v2",
            "template_name": "compact",
            "full_name": "Alice Student",
            "email": "alice@example.edu",
            "education": "B.Tech CSE, 2027",
            "skills": "Python, SQL, Machine Learning",
            "save_as_new": "1",
        },
        follow_redirects=True,
    )
    assert v2.status_code == 200
    assert Resume.query.filter_by(user_id=student_user.user_id, source="built").count() == 2

    # Export PDF (valid %PDF- bytes stored outside web root)
    pdf_resp = client.get(f"/resumes/{resume.resume_id}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.mimetype == "application/pdf"
    assert pdf_resp.data.startswith(b"%PDF-")
    db.session.refresh(resume)
    assert os.path.exists(os.path.join(app.config["GENERATED_RESUMES_FOLDER"], resume.file_path))

    # Another user cannot export this PDF
    other = User(name="Other", email="other_builder@example.edu", role="student", email_verified=True)
    other.set_password("OtherPass123!")
    db.session.add(other)
    db.session.commit()
    client.post("/auth/logout", data={"csrf_token": csrf})
    login_as(client, "other_builder@example.edu", "OtherPass123!")
    assert client.get(f"/resumes/{resume.resume_id}/pdf").status_code == 404


def test_builder_ats_ai_check_and_quota_personal_key_prompt(app, client, student_user):
    from app.models.identity import ConsentLog
    from app.models.system import AIUsageLog

    db.session.add(
        ConsentLog(user_id=student_user.user_id, purpose="ai_analysis", policy_version="1.0", granted=True)
    )
    # Simulate application daily quota exhausted
    app.config["AI_DAILY_LIMIT_PER_USER"] = 1
    db.session.add(
        AIUsageLog(user_id=student_user.user_id, feature="resume_analysis", key_mode="application", status="Available")
    )
    db.session.commit()

    login_as(client, "alice@example.edu", "StrongPass123!")
    csrf = extract_csrf(client.get("/resumes/builder").data)

    resp = client.post(
        "/resumes/builder/ats-ai-check",
        json={
            "text": "Alice Student\nalice@example.edu | github.com/alice\nEducation\nB.Tech CSE\nSkills\nPython\nProjects\nPortal"
        },
        headers={"X-CSRFToken": csrf},
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ats"]["score"] >= 80
    assert data["quota_exceeded"] is True
    assert data["ai_status"] == "Quota Exceeded"


def test_builder_tailor_jd_returns_summary_bullet_and_skills(app, client, student_user, monkeypatch):
    import json
    from types import SimpleNamespace
    from app.models.identity import ConsentLog
    from app.services import gemini_service

    db.session.add(
        ConsentLog(user_id=student_user.user_id, purpose="ai_analysis", policy_version="1.0", granted=True)
    )
    db.session.commit()

    class _MockModels:
        def generate_content(self, **kwargs):
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "tailored_summary": "Python & Flask developer focused on REST APIs.",
                        "suggested_project_bullet": "Built REST APIs using Flask and MySQL.",
                    }
                )
            )

    monkeypatch.setattr(
        gemini_service.genai, "Client", lambda api_key=None: SimpleNamespace(models=_MockModels())
    )
    app.config["GEMINI_API_KEY"] = "test-key"

    login_as(client, "alice@example.edu", "StrongPass123!")
    csrf = extract_csrf(client.get("/resumes/builder").data)

    resp = client.post(
        "/resumes/builder/tailor-jd",
        json={
            "role": "Backend Intern",
            "jd_text": "Looking for Python, Flask, and REST APIs.",
            "resume_text": "Skills: Python, Flask. Projects: Built a web app.",
        },
        headers={"X-CSRFToken": csrf},
    )
    assert resp.status_code == 200
    payload = resp.get_json()
    assert "Python" in payload["extracted_skills"]
    assert "Flask" in payload["tailored_summary"]
    assert "REST APIs" in payload["suggested_project_bullet"]


def test_student_default_resume_vs_create_new_options(app, client, student_user):
    login_as(client, "alice@example.edu", "StrongPass123!")

    # 1. Student fills profile details and chooses Option 1 ("use_default")
    prof_page = client.get("/profile")
    assert prof_page.status_code == 200
    assert b"Option 1: Use Default Student Resume" in prof_page.data
    assert b"Option 2: Create a New Resume" in prof_page.data
    csrf = extract_csrf(prof_page.data)

    resp = client.post(
        "/profile",
        data={
            "csrf_token": csrf,
            "college": "Institute of Engineering",
            "degree": "B.Tech",
            "branch": "CSE",
            "graduation_year": "2026",
            "cgpa": "8.65",
            "backlogs": "0",
            "phone": "9876543210",
            "interests": "Python, Flask, React, MySQL",
            "resume_option": "use_default",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    default_res = Resume.query.filter_by(user_id=student_user.user_id, title="Default Student Resume").first()
    assert default_res is not None
    assert "Institute of Engineering" in default_res.parsed_text
    assert "Python" in default_res.parsed_text
    assert default_res.content_json.get("projects")
    assert default_res.content_json.get("summary")

    # 2. Student can also choose Option 2 ("Create a New Resume" /resumes/builder?mode=new)
    new_builder = client.get("/resumes/builder?mode=new")
    assert new_builder.status_code == 200
    assert b"1. Use Default Resume" in new_builder.data
    assert b"2. Create a New Resume" in new_builder.data

    # 3. Direct POST /resumes/use-default endpoint works and returns JSON or redirects
    use_def_resp = client.post(
        "/resumes/use-default",
        json={"template_name": "classic"},
        headers={"X-CSRFToken": csrf},
    )
    assert use_def_resp.status_code == 200
    assert use_def_resp.get_json()["title"] == "Default Student Resume"


def test_local_uploaded_resume_auto_ats_and_default_apply(app, client, student_user):
    import io
    from decimal import Decimal
    from reportlab.pdfgen import canvas
    from app.models.jobs import Application, Company, InternshipJob
    from app.models.resumes import ATSCheck

    prof = student_user.student_profile
    prof.cgpa = Decimal("8.50")
    prof.backlogs = 0
    prof.branch = "CSE"
    prof.graduation_year = 2026

    comp = Company(company_name="LocalDefaultCorp")
    db.session.add(comp)
    db.session.flush()
    job = InternshipJob(
        company_id=comp.company_id,
        title="Python Developer",
        min_cgpa=Decimal("7.00"),
        max_backlogs=0,
        allowed_branches=["CSE"],
        graduation_year=2026,
        requirements="Required: Python, Flask, SQL.",
        status="open",
    )
    db.session.add(job)
    db.session.commit()

    # Build a valid local PDF in memory
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 750, "Alice Student - alice@example.edu")
    c.drawString(72, 730, "Education: B.Tech CSE 2026")
    c.drawString(72, 710, "Skills: Python, Flask, SQL, Git")
    c.drawString(72, 690, "Projects: Built Placement Portal with Python and Flask")
    c.save()
    buf.seek(0)

    login_as(client, "alice@example.edu", "StrongPass123!")
    up_page = client.get("/resumes/upload")
    csrf = extract_csrf(up_page.data)

    # 1. Student uploads local PDF resume -> ATS check runs automatically
    up_resp = client.post(
        "/resumes/upload",
        data={
            "csrf_token": csrf,
            "title": "My Local Uploaded Resume",
            "file": (buf, "local_resume.pdf", "application/pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert up_resp.status_code == 200
    local_res = Resume.query.filter_by(user_id=student_user.user_id, source="uploaded").first()
    assert local_res is not None
    # Verify ATS check was created automatically upon upload
    ats = ATSCheck.query.filter_by(resume_id=local_res.resume_id).first()
    assert ats is not None and ats.score > 0
    assert b"ATS-Friendliness Guidance:" in up_resp.data

    # 2. Pressing Default (/resumes/use-default) now picks the student's uploaded local resume
    def_resp = client.post(
        "/resumes/use-default",
        json={},
        headers={"X-CSRFToken": csrf},
    )
    assert def_resp.status_code == 200
    assert def_resp.get_json()["resume_id"] == local_res.resume_id
    assert def_resp.get_json()["source"] == "uploaded"

    # 3. Applying for a job with resume_mode="default" takes the uploaded local resume
    apply_resp = client.post(
        "/applications",
        data={
            "csrf_token": csrf,
            "job_id": str(job.job_id),
            "resume_mode": "default",
            "action": "apply",
        },
    )
    assert apply_resp.status_code == 302
    app_row = Application.query.filter_by(user_id=student_user.user_id, job_id=job.job_id).first()
    assert app_row is not None
    assert app_row.resume_id == local_res.resume_id
