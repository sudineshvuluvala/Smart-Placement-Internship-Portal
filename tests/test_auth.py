from datetime import timedelta
from app.extensions import db
from app.models.base import utcnow
from app.models.identity import EmailVerificationToken, PasswordResetToken, User
from app.services.security import generate_raw_token, hash_token
from tests.conftest import extract_csrf, login_as


def test_register_and_verify_email(app, client):
    resp = client.get("/auth/register")
    assert resp.status_code == 200
    csrf = extract_csrf(resp.data)

    with client.session_transaction() as sess:
        answer = sess["captcha_answer"]

    post_resp = client.post(
        "/auth/register",
        data={
            "csrf_token": csrf,
            "name": "New Student",
            "email": "newstudent@example.edu",
            "password": "Password123!",
            "role": "student",
            "captcha_answer": answer,
        },
        follow_redirects=False,
    )
    assert post_resp.status_code == 302

    user = User.query.filter_by(email="newstudent@example.edu").first()
    assert user is not None
    assert user.email_verified is False
    assert user.role == "student"

    # Unverified user cannot log in
    login_resp = client.get("/auth/login")
    login_csrf = extract_csrf(login_resp.data)
    blocked = client.post(
        "/auth/login",
        data={
            "csrf_token": login_csrf,
            "email": "newstudent@example.edu",
            "password": "Password123!",
        },
    )
    assert blocked.status_code == 403


def test_register_rejects_bad_captcha(client):
    resp = client.get("/auth/register")
    csrf = extract_csrf(resp.data)
    bad = client.post(
        "/auth/register",
        data={
            "csrf_token": csrf,
            "name": "Bad Captcha",
            "email": "bad@example.edu",
            "password": "Password123!",
            "role": "student",
            "captcha_answer": "999",
        },
    )
    assert bad.status_code == 400
    assert User.query.filter_by(email="bad@example.edu").first() is None


def test_email_verification_single_use_and_expiry(app, client):
    user = User(name="Verify User", email="verify@example.edu", role="student", email_verified=False)
    user.set_password("Password123!")
    db.session.add(user)
    db.session.flush()

    raw = generate_raw_token()
    db.session.add(
        EmailVerificationToken(
            user_id=user.user_id,
            token_hash=hash_token(raw),
            expires_at=utcnow() + timedelta(hours=1),
        )
    )
    db.session.commit()

    first = client.get(f"/auth/verify/{raw}", follow_redirects=True)
    assert first.status_code == 200
    db.session.refresh(user)
    assert user.email_verified is True

    # Second use must fail
    second = client.get(f"/auth/verify/{raw}")
    assert second.status_code == 400


def test_password_reset_single_use_and_expired(app, client, student_user):
    raw = generate_raw_token()
    db.session.add(
        PasswordResetToken(
            user_id=student_user.user_id,
            token_hash=hash_token(raw),
            expires_at=utcnow() + timedelta(minutes=15),
        )
    )
    db.session.commit()

    page = client.get(f"/auth/reset/{raw}")
    assert page.status_code == 200
    csrf = extract_csrf(page.data)

    ok = client.post(
        f"/auth/reset/{raw}",
        data={"csrf_token": csrf, "password": "NewStrongPassword!1"},
        follow_redirects=True,
    )
    assert ok.status_code == 200
    db.session.refresh(student_user)
    assert student_user.check_password("NewStrongPassword!1") is True

    # Second use rejected
    reuse = client.get(f"/auth/reset/{raw}")
    assert reuse.status_code == 400

    # Expired token rejected
    expired_raw = generate_raw_token()
    db.session.add(
        PasswordResetToken(
            user_id=student_user.user_id,
            token_hash=hash_token(expired_raw),
            expires_at=utcnow() - timedelta(minutes=5),
        )
    )
    db.session.commit()
    expired_resp = client.get(f"/auth/reset/{expired_raw}")
    assert expired_resp.status_code == 400


def test_rbac_enforcement(client, student_user, admin_user, recruiter_user):
    login_as(client, "alice@example.edu", "StrongPass123!")
    assert client.get("/student/dashboard").status_code == 200
    assert client.get("/admin/dashboard").status_code == 403
    assert client.get("/recruiter/dashboard").status_code == 403

    # Logout and log in as admin
    dash = client.get("/student/dashboard")
    csrf = extract_csrf(dash.data)
    client.post("/auth/logout", data={"csrf_token": csrf})

    login_as(client, "admin@example.edu", "AdminPass123!")
    assert client.get("/admin/dashboard").status_code == 200
    assert client.get("/student/dashboard").status_code == 403


def test_recruiter_registration_and_role_login_links(app, client):
    home = client.get("/")
    assert b"Login" in home.data
    assert b"Register" in home.data
    assert b"Student Login" not in home.data

    reg_page = client.get("/auth/register")
    assert reg_page.status_code == 200
    csrf = extract_csrf(reg_page.data)
    with client.session_transaction() as sess:
        answer = sess["captcha_answer"]

    resp = client.post(
        "/auth/register",
        data={
            "csrf_token": csrf,
            "role": "recruiter",
            "name": "Priya Recruiter",
            "designation": "HR Lead",
            "company_name": "NextGen Systems",
            "website": "https://nextgen.example.com",
            "email": "priya@nextgen.example.com",
            "password": "RecruiterPass123!",
            "captcha_answer": answer,
        },
    )
    assert resp.status_code == 302
    rec_user = User.query.filter_by(email="priya@nextgen.example.com").first()
    assert rec_user is not None
    assert rec_user.role == "recruiter"
    assert rec_user.recruiter_profile is not None
    assert rec_user.recruiter_profile.company.company_name == "NextGen Systems"
