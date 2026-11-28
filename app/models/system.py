from app.extensions import db
from app.models.base import TimestampMixin, utcnow


class AISetting(TimestampMixin, db.Model):
    """Per-user AI key mode and encrypted personal-key reference (never raw keys)."""

    __tablename__ = "ai_settings"

    setting_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), unique=True, nullable=False
    )
    key_mode = db.Column(db.String(20), nullable=False, default="application")  # application/personal
    encrypted_key_reference = db.Column(db.Text, nullable=True)
    storage_mode = db.Column(db.String(20), nullable=False, default="session")  # session/persistent

    user = db.relationship("User", back_populates="ai_setting")


class AIUsageLog(db.Model):
    """AI quota & diagnostic logs (strictly NO resume text and NO API keys)."""

    __tablename__ = "ai_usage_logs"

    log_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    feature = db.Column(db.String(60), nullable=False)
    key_mode = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(40), nullable=False)
    duration_ms = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class Notification(TimestampMixin, db.Model):
    """In-app and email deadline/status alerts."""

    __tablename__ = "notifications"

    notification_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    type = db.Column(db.String(40), nullable=False)
    message = db.Column(db.Text, nullable=False)
    channel = db.Column(db.String(20), nullable=False, default="in_app")  # in_app/email
    read_at = db.Column(db.DateTime(timezone=True), nullable=True)
    sent_at = db.Column(db.DateTime(timezone=True), nullable=True)


class AuditLog(db.Model):
    """Administrative and security audit trail."""

    __tablename__ = "audit_logs"

    log_id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True, index=True
    )
    action = db.Column(db.String(100), nullable=False, index=True)
    entity = db.Column(db.String(60), nullable=False)
    entity_id = db.Column(db.Integer, nullable=True)
    details = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False, index=True)
