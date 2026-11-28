from app.models.identity import ConsentLog
from app.services.security import has_active_consent
from tests.conftest import extract_csrf, login_as


def test_profile_update_and_xss_escaping(app, client, student_user):
    login_as(client, "alice@example.edu", "StrongPass123!")
    resp = client.get("/profile")
    assert resp.status_code == 200
    csrf = extract_csrf(resp.data)

    xss_payload = "<script>alert('xss')</script>"
    update = client.post(
        "/profile",
        data={
            "csrf_token": csrf,
            "college": "ABC Engineering College",
            "degree": "B.Tech",
            "branch": "CSE",
            "graduation_year": "2027",
            "cgpa": "8.75",
            "backlogs": "0",
            "interests": xss_payload,
        },
        follow_redirects=True,
    )
    assert update.status_code == 200
    assert b"<script>alert('xss')</script>" not in update.data
    assert b"&lt;script&gt;alert(&#39;xss&#39;)&lt;/script&gt;" in update.data

    # Invalid CGPA rejected
    bad = client.post(
        "/profile",
        data={"csrf_token": csrf, "cgpa": "12.50", "backlogs": "0"},
    )
    assert bad.status_code == 400


def test_consent_grant_and_withdraw(app, client, student_user):
    login_as(client, "alice@example.edu", "StrongPass123!")
    assert has_active_consent(student_user.user_id) is False

    resp = client.get("/consent")
    csrf = extract_csrf(resp.data)

    grant_resp = client.post(
        "/consent",
        data={"csrf_token": csrf, "action": "grant"},
        follow_redirects=True,
    )
    assert grant_resp.status_code == 200
    assert has_active_consent(student_user.user_id) is True

    withdraw_resp = client.post(
        "/consent",
        data={"csrf_token": csrf, "action": "withdraw"},
        follow_redirects=True,
    )
    assert withdraw_resp.status_code == 200
    assert has_active_consent(student_user.user_id) is False

    logs = ConsentLog.query.filter_by(user_id=student_user.user_id).all()
    assert len(logs) == 2
