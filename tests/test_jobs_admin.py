import io
from decimal import Decimal
from app.extensions import db
from app.models.jobs import Application, ApplicationStatusHistory, Company, InternshipJob
from app.models.system import AuditLog
from app.services.eligibility import check_student_eligibility
from tests.conftest import extract_csrf, login_as


def test_eligibility_rules_and_plain_language_reasons(app, student_user):
    prof = student_user.student_profile
    prof.cgpa = Decimal("6.80")
    prof.backlogs = 1
    prof.branch = "ECE"
    prof.graduation_year = 2027
    db.session.commit()

    company = Company(company_name="TechCo")
    db.session.add(company)
    db.session.flush()

    job = InternshipJob(
        company_id=company.company_id,
        title="SDE Intern",
        min_cgpa=Decimal("7.50"),
        max_backlogs=0,
        allowed_branches=["CSE", "IT"],
        graduation_year=2026,
    )
    ok, reasons = check_student_eligibility(prof, job)
    assert ok is False
    assert len(reasons) == 4
    assert any("CGPA" in r for r in reasons)
    assert any("backlogs" in r.lower() for r in reasons)
    assert any("Branch" in r for r in reasons)
    assert any("Graduation year" in r for r in reasons)

    # Make student eligible
    prof.cgpa = Decimal("8.20")
    prof.backlogs = 0
    prof.branch = "CSE"
    prof.graduation_year = 2026
    ok2, reasons2 = check_student_eligibility(prof, job)
    assert ok2 is True
    assert reasons2 == []


def test_apply_duplicate_prevention_and_status_history(app, client, student_user, admin_user):
    prof = student_user.student_profile
    prof.cgpa = Decimal("8.50")
    prof.backlogs = 0
    prof.branch = "CSE"
    prof.graduation_year = 2027

    comp = Company(company_name="Innotech")
    db.session.add(comp)
    db.session.flush()
    job = InternshipJob(
        company_id=comp.company_id,
        title="Backend Intern",
        min_cgpa=Decimal("7.00"),
        max_backlogs=0,
        allowed_branches=["CSE"],
        graduation_year=2027,
        status="open",
    )
    db.session.add(job)
    db.session.commit()

    login_as(client, "alice@example.edu", "StrongPass123!")
    csrf = extract_csrf(client.get("/opportunities").data)

    # Apply
    apply_resp = client.post(
        "/applications",
        json={"job_id": job.job_id, "action": "apply"},
        headers={"X-CSRFToken": csrf},
    )
    assert apply_resp.status_code == 201
    app_id = apply_resp.get_json()["application_id"]

    # Duplicate blocked
    dup = client.post(
        "/applications",
        json={"job_id": job.job_id, "action": "apply"},
        headers={"X-CSRFToken": csrf},
    )
    assert dup.status_code == 409

    # Admin updates status to Shortlisted -> history recorded
    client.post("/auth/logout", data={"csrf_token": csrf})
    login_as(client, "admin@example.edu", "AdminPass123!")
    admin_csrf = extract_csrf(client.get("/admin/dashboard").data)
    patch_resp = client.patch(
        f"/applications/{app_id}/status",
        json={"status": "Shortlisted"},
        headers={"X-CSRFToken": admin_csrf},
    )
    assert patch_resp.status_code == 200
    assert Application.query.get(app_id).status == "Shortlisted"
    history = ApplicationStatusHistory.query.filter_by(application_id=app_id).all()
    assert [h.new_status for h in history] == ["Applied", "Shortlisted"]


def test_admin_csv_import_and_override_audit(app, client, student_user, admin_user):
    login_as(client, "admin@example.edu", "AdminPass123!")
    csrf = extract_csrf(client.get("/admin/dashboard").data)

    csv_data = (
        "name,email,branch,cgpa,graduation_year,backlogs\n"
        "Good Student,good@example.edu,CSE,8.5,2027,0\n"
        "Bad CGPA,badcgpa@example.edu,CSE,15.0,2027,0\n"
    )
    imp = client.post(
        "/admin/import/students",
        data={
            "csrf_token": csrf,
            "file": (io.BytesIO(csv_data.encode("utf-8")), "students.csv", "text/csv"),
        },
        content_type="multipart/form-data",
    )
    assert imp.status_code == 200
    res = imp.get_json()
    assert res["imported"] == 1
    assert len(res["errors"]) == 1

    # Eligibility override creates audit log
    comp = Company(company_name="OverrideCorp")
    db.session.add(comp)
    db.session.flush()
    job = InternshipJob(company_id=comp.company_id, title="Special Role", min_cgpa=Decimal("9.9"))
    db.session.add(job)
    db.session.commit()

    ov = client.post(
        "/admin/override-eligibility",
        json={"user_id": student_user.user_id, "job_id": job.job_id, "reason": "Dean approval"},
        headers={"X-CSRFToken": csrf},
    )
    assert ov.status_code == 201
    assert AuditLog.query.filter_by(action="eligibility_override").count() == 1


def test_admin_can_add_company_without_url_scheme(app, client, admin_user):
    login_as(client, "admin@example.edu", "AdminPass123!")
    page = client.get("/admin/companies")
    assert page.status_code == 200
    csrf = extract_csrf(page.data)

    resp = client.post(
        "/admin/companies",
        data={"csrf_token": csrf, "company_name": "Globex  Corp", "website": "globex.com", "description": "Tech"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    comp = Company.query.filter_by(company_name="Globex Corp").first()
    assert comp is not None and comp.website == "https://globex.com"
    assert b"Globex Corp" in resp.data

    dup = client.post(
        "/admin/companies",
        data={"csrf_token": csrf, "company_name": "globex corp"},
        follow_redirects=True,
    )
    assert b"already exists" in dup.data
    assert Company.query.count() == 1


def test_complete_recruiter_post_student_apply_recruiter_mail_admin_audit(
    app, client, student_user, recruiter_user, admin_user
):
    from app.models.resumes import Resume
    from app.models.system import Notification

    prof = student_user.student_profile
    prof.degree = "B.Tech"
    prof.branch = "CSE"
    prof.cgpa = Decimal("8.40")
    prof.backlogs = 0
    prof.graduation_year = 2026

    resume = Resume(
        user_id=student_user.user_id,
        title="Full Stack Resume",
        source="built",
        parsed_text="Skills: Python, Flask, React, MySQL, REST APIs. Projects: Built a portal.",
    )
    db.session.add(resume)
    db.session.commit()

    # 1. Recruiter logs in and posts a job -> student gets notification
    login_as(client, "recruiter@company.com", "RecruiterPass123!")
    rec_dash = client.get("/recruiter/dashboard")
    assert rec_dash.status_code == 200
    rec_csrf = extract_csrf(rec_dash.data)

    post_job = client.post(
        "/recruiter/jobs",
        data={
            "csrf_token": rec_csrf,
            "company_name": "Acme Cloud",
            "title": "Python Full Stack Engineer",
            "type": "placement",
            "location": "Hyderabad",
            "min_cgpa": "7.0",
            "max_backlogs": "0",
            "allowed_branches": "CSE, IT",
            "graduation_year": "2026",
            "requirements": "Required: Python, Flask, React, MySQL, REST APIs.",
        },
        follow_redirects=True,
    )
    assert post_job.status_code == 200
    job = InternshipJob.query.filter_by(title="Python Full Stack Engineer").first()
    assert job is not None
    assert Notification.query.filter_by(user_id=student_user.user_id, type=f"new_job_{job.job_id}").count() == 1
    client.post("/auth/logout", data={"csrf_token": rec_csrf})

    # 2. Student logs in, checks skill match on /opportunities, and applies with resume
    login_as(client, "alice@example.edu", "StrongPass123!")
    opp_page = client.get("/opportunities")
    assert b"Skill Match:" in opp_page.data
    assert b"Python Full Stack Engineer" in opp_page.data
    st_csrf = extract_csrf(opp_page.data)

    app_resp = client.post(
        "/applications",
        json={"job_id": job.job_id, "resume_id": resume.resume_id, "action": "apply"},
        headers={"X-CSRFToken": st_csrf},
    )
    assert app_resp.status_code == 201
    app_id = app_resp.get_json()["application_id"]
    client.post("/auth/logout", data={"csrf_token": st_csrf})

    # 3. Recruiter logs in, sees applicant skill match %, and sends email to student
    login_as(client, "recruiter@company.com", "RecruiterPass123!")
    rec_dash2 = client.get("/recruiter/dashboard")
    assert b"JD Skill Match:" in rec_dash2.data
    assert b"alice@example.edu" in rec_dash2.data
    rec_csrf2 = extract_csrf(rec_dash2.data)

    # Recruiter must write the mail manually: empty subject/message is rejected
    empty = client.post(
        f"/recruiter/applications/{app_id}/send-mail",
        json={"subject": "", "message": ""},
        headers={"X-CSRFToken": rec_csrf2},
    )
    assert empty.status_code == 400

    mail_resp = client.post(
        f"/recruiter/applications/{app_id}/send-mail",
        json={
            "subject": "Selected - Python Full Stack Engineer",
            "message": "Your resume skills matched our JD. You have been selected!",
            "new_status": "Selected",
            "interview_date": "2026-12-05",
            "interview_time": "10:30",
            "interview_mode": "Online",
            "interview_location": "https://meet.example.com/abc",
        },
        headers={"X-CSRFToken": rec_csrf2},
    )
    assert mail_resp.status_code == 200
    sent_note = Notification.query.filter_by(user_id=student_user.user_id, type=f"recruiter_mail_app_{app_id}").first()
    assert "2026-12-05" in sent_note.message and "10:30" in sent_note.message
    assert db.session.get(Application, app_id).status == "Selected"
    # Verify job automatically updated to closed once target openings (1) are selected
    assert db.session.get(InternshipJob, job.job_id).status == "closed"
    assert Notification.query.filter_by(user_id=student_user.user_id, type=f"recruiter_mail_app_{app_id}").count() == 1

    # Recruiter can also manually toggle job status via /recruiter/jobs/<job_id>/status
    reopen_resp = client.post(
        f"/recruiter/jobs/{job.job_id}/status",
        json={"status": "open"},
        headers={"X-CSRFToken": rec_csrf2},
    )
    assert reopen_resp.status_code == 200
    assert db.session.get(InternshipJob, job.job_id).status == "open"
    client.post("/auth/logout", data={"csrf_token": rec_csrf2})

    # 3b. Student logs in and sends a reply email back to the recruiter using student's email
    login_as(client, "alice@example.edu", "StrongPass123!")
    apps_page = client.get("/applications")
    assert apps_page.status_code == 200
    st_csrf2 = extract_csrf(apps_page.data)
    st_mail_resp = client.post(
        f"/applications/{app_id}/send-mail",
        json={
            "subject": "Thank you - Python Full Stack Engineer",
            "message": "Thank you for selecting me! I confirm my availability.",
        },
        headers={"X-CSRFToken": st_csrf2},
    )
    assert st_mail_resp.status_code == 200
    assert Notification.query.filter_by(user_id=recruiter_user.user_id, type=f"student_mail_app_{app_id}").count() == 1
    client.post("/auth/logout", data={"csrf_token": st_csrf2})

    # 4. Admin logs in and checks the complete process on /admin/dashboard
    login_as(client, "admin@example.edu", "AdminPass123!")
    admin_dash = client.get("/admin/dashboard")
    assert admin_dash.status_code == 200
    assert b"Python Full Stack Engineer" in admin_dash.data
    assert b"recruiter_post_job" in admin_dash.data
    assert b"student_application" in admin_dash.data
    assert b"recruiter_email_applicant" in admin_dash.data
