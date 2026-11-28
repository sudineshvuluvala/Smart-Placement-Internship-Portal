import re
import pytest
from app import create_app
from app.extensions import db
from app.models.identity import StudentProfile, User


@pytest.fixture()
def app():
    """Create a fresh Flask app with an in-memory SQLite DB for each test."""
    test_app = create_app("testing")
    with test_app.app_context():
        db.create_all()
        yield test_app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def extract_csrf(html_bytes: bytes) -> str:
    """Extract CSRF token from rendered HTML form."""
    match = re.search(
        rb'name="csrf_token"[^>]*value="([^"]+)"',
        html_bytes,
    )
    assert match is not None, "CSRF token not found in HTML response"
    return match.group(1).decode("utf-8")


@pytest.fixture()
def student_user(app):
    user = User(
        name="Alice Student",
        email="alice@example.edu",
        role="student",
        email_verified=True,
        is_active=True,
    )
    user.set_password("StrongPass123!")
    db.session.add(user)
    db.session.flush()
    db.session.add(StudentProfile(user_id=user.user_id, college="Test Institute"))
    db.session.commit()
    return user


@pytest.fixture()
def admin_user(app):
    user = User(
        name="Admin Officer",
        email="admin@example.edu",
        role="admin",
        email_verified=True,
        is_active=True,
    )
    user.set_password("AdminPass123!")
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture()
def recruiter_user(app):
    user = User(
        name="Bob Recruiter",
        email="recruiter@company.com",
        role="recruiter",
        email_verified=True,
        is_active=True,
    )
    user.set_password("RecruiterPass123!")
    db.session.add(user)
    db.session.commit()
    return user


def login_as(client, email: str, password: str):
    resp = client.get("/auth/login")
    csrf = extract_csrf(resp.data)
    return client.post(
        "/auth/login",
        data={"csrf_token": csrf, "email": email, "password": password},
        follow_redirects=True,
    )
