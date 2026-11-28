from datetime import timedelta
from app.extensions import db
from app.models.base import utcnow
from app.models.identity import ConsentLog
from app.models.jobs import Company, InternshipJob
from app.models.resumes import ATSCheck, CoverLetter, Resume
from app.models.skills import EvidenceItem
from app.models.system import Notification
from app.services.notifier import dispatch_deadline_reminders
from tests.conftest import extract_csrf, login_as


def test_ats_checker_route(app, client, student_user):
    resume = Resume(
        user_id=student_user.user_id,
        title="ATS Test Resume",
        source="uploaded",
        parsed_text=(
            "Alice Student\nalice@example.edu | github.com/alice\n"
            "Education\nB.Tech CSE 2027\n"
            "Skills\nPython, Flask\n"
            "Projects\nPlacement Portal\n"
        ),
    )
    db.session.add(resume)
    db.session.commit()

    login_as(client, "alice@example.edu", "StrongPass123!")
    csrf = extract_csrf(client.get(f"/resumes/{resume.resume_id}").data)

    resp = client.post(
        f"/resumes/{resume.resume_id}/ats-check",
        data={"csrf_token": csrf},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"ATS-friendliness guidance" in resp.data
    assert ATSCheck.query.filter_by(resume_id=resume.resume_id).count() == 1


def test_deadline_reminders_3d_and_1d_deduplicated(app, student_user):
    comp = Company(company_name="RemindCo")
    db.session.add(comp)
    db.session.flush()

    now = utcnow()
    j3 = InternshipJob(company_id=comp.company_id, title="Job 3D", status="open", deadline=now + timedelta(days=2, hours=12))
    j1 = InternshipJob(company_id=comp.company_id, title="Job 1D", status="open", deadline=now + timedelta(hours=18))
    db.session.add_all([j3, j1])
    db.session.commit()

    first_run = dispatch_deadline_reminders()
    assert first_run == 2
    assert Notification.query.filter_by(user_id=student_user.user_id).count() == 2

    # Second run must not duplicate
    second_run = dispatch_deadline_reminders()
    assert second_run == 0


def test_cover_letter_interview_and_evidence(app, client, student_user):
    db.session.add(
        ConsentLog(user_id=student_user.user_id, purpose="ai_analysis", policy_version="1.0", granted=True)
    )
    resume = Resume(
        user_id=student_user.user_id,
        title="SDE Resume",
        source="built",
        parsed_text="Skills: Python, Flask. Projects: Built a portal.",
    )
    db.session.add(resume)
    db.session.commit()

    login_as(client, "alice@example.edu", "StrongPass123!")
    csrf = extract_csrf(client.get("/cover-letter").data)

    # Generate draft (not saved yet)
    gen = client.post(
        "/cover-letter",
        data={
            "csrf_token": csrf,
            "resume_id": resume.resume_id,
            "role": "Backend Intern",
            "jd_text": "Looking for Python and Flask intern.",
        },
    )
    assert gen.status_code == 200
    assert b"Approve &amp; Save Cover Letter" in gen.data
    assert CoverLetter.query.count() == 0

    # Mock interview start + answer
    start = client.post(
        "/interview/start",
        json={"role": "Backend Intern", "jd_text": "Python, Flask, SQL"},
        headers={"X-CSRFToken": csrf},
    )
    assert start.status_code == 201
    sid = start.get_json()["session_id"]

    ans = client.post(
        "/interview/answer",
        json={"session_id": sid, "question_index": 0, "answer": "I built a Flask app with MySQL."},
        headers={"X-CSRFToken": csrf},
    )
    assert ans.status_code == 200
    assert "advisory" in ans.get_json()["feedback"]["disclaimer"].lower()

    # Evidence item
    ev = client.post(
        "/evidence",
        data={
            "csrf_token": csrf,
            "type": "project",
            "title": "GitHub Repo",
            "url": "https://github.com/example/repo",
        },
        follow_redirects=True,
    )
    assert ev.status_code == 200
    assert EvidenceItem.query.filter_by(user_id=student_user.user_id).count() == 1


def test_admin_analytics_and_exports(app, client, admin_user):
    login_as(client, "admin@example.edu", "AdminPass123!")
    an_json = client.get("/admin/analytics", headers={"Accept": "application/json"})
    assert an_json.status_code == 200
    assert "ai_usage_count" in an_json.get_json()

    csv_resp = client.get("/admin/export?format=csv")
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.mimetype

    pdf_resp = client.get("/admin/export?format=pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.data.startswith(b"%PDF-")
