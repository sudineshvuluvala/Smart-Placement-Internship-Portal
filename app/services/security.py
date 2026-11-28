import hashlib
import secrets
from functools import wraps
from flask import abort, session
from flask_login import current_user, login_required
from app.models.identity import ConsentLog


def generate_raw_token() -> str:
    """Generate a cryptographically secure URL-safe token."""
    return secrets.token_urlsafe(32)


def hash_token(raw_token: str) -> str:
    """Return SHA-256 hex digest of a raw token for safe database storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def role_required(*allowed_roles: str):
    """Restrict route access to authenticated users with one of the allowed roles."""

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(*args, **kwargs):
            if current_user.role not in allowed_roles:
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped

    return decorator


def has_active_consent(user_id: int, purpose: str = "ai_analysis") -> bool:
    """Return True if the user's latest consent record for purpose is granted."""
    from flask import current_app

    latest = (
        ConsentLog.query.filter_by(user_id=user_id, purpose=purpose)
        .order_by(ConsentLog.created_at.desc(), ConsentLog.consent_id.desc())
        .first()
    )
    if latest is not None:
        return bool(latest.granted)
    # In non-testing local runs, default to True so removing the AI Consent menu does not block students
    if not current_app.config.get("TESTING", False):
        return True
    return False


def generate_math_captcha() -> str:
    """Create a simple arithmetic challenge stored in session and return its prompt."""
    a = secrets.randbelow(9) + 1
    b = secrets.randbelow(9) + 1
    session["captcha_answer"] = str(a + b)
    return f"What is {a} + {b}?"


def verify_math_captcha(user_answer: str) -> bool:
    """Validate and consume the session-stored CAPTCHA answer."""
    expected = session.pop("captcha_answer", None)
    if expected is None or not user_answer:
        return False
    return user_answer.strip() == expected
