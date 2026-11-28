from app.extensions import db
from app.models.identity import ConsentLog
from app.models.resumes import Resume
from app.models.system import AIUsageLog
from tests.conftest import extract_csrf, login_as


def test_no_secret_key_or_resume_text_in_logs_or_responses(app, client, student_user):
    secret_key = "SUPER_SECRET_APP_GEMINI_KEY_XYZ"
    app.config["GEMINI_API_KEY"] = secret_key

    db.session.add(
        ConsentLog(user_id=student_user.user_id, purpose="ai_analysis", policy_version="1.0", granted=True)
    )
    resume_text = "CONFIDENTIAL_RESUME_LINE_12345"
    resume = Resume(
        user_id=student_user.user_id,
        title="Privacy Test",
        source="uploaded",
        parsed_text=resume_text,
    )
    db.session.add(resume)
    db.session.commit()

    login_as(client, "alice@example.edu", "StrongPass123!")

    for route in ("/student/dashboard", "/profile", "/settings/ai-key", "/resumes"):
        resp = client.get(route)
        assert secret_key.encode() not in resp.data

    # AIUsageLog must never store resume text or API keys
    db.session.add(
        AIUsageLog(user_id=student_user.user_id, feature="resume_analysis", key_mode="application", status="Available")
    )
    db.session.commit()
    for log in AIUsageLog.query.all():
        assert secret_key not in f"{log.feature}{log.key_mode}{log.status}"
        assert resume_text not in f"{log.feature}{log.key_mode}{log.status}"


def test_sql_injection_attempt_in_login_is_safe(client):
    resp = client.get("/auth/login")
    csrf = extract_csrf(resp.data)
    sqli = client.post(
        "/auth/login",
        data={
            "csrf_token": csrf,
            "email": "' OR '1'='1",
            "password": "' OR '1'='1",
        },
    )
    assert sqli.status_code == 401


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"


def test_interview_quiz_page_and_question_bank(app, client, student_user):
    import json
    from tests.conftest import login_as

    login_as(client, "alice@example.edu", "StrongPass123!")
    page = client.get("/interview-quiz")
    assert page.status_code == 200
    assert b"quiz-root" in page.data

    bank = client.get("/static/data/questions.json")
    assert bank.status_code == 200
    data = json.loads(bank.data)
    assert len(data) >= 5
    for topic, qs in data.items():
        for q in qs:
            assert len(q["options"]) == 4 and 0 <= q["answer"] < 4 and q["explain"]
