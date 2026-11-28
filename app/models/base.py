from datetime import datetime, timezone
from app.extensions import db


def utcnow() -> datetime:
    """Return current UTC-aware datetime."""
    return datetime.now(timezone.utc)


class TimestampMixin:
    """Reusable created_at and updated_at timestamp columns."""

    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
