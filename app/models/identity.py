from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from flask_login import UserMixin
from app.extensions import db
from app.models.base import TimestampMixin, utcnow

_ph = PasswordHasher()


class User(UserMixin, TimestampMixin, db.Model):
    """Core user account for student, admin, and recruiter roles."""

    __tablename__ = "users"

    user_id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(30), nullable=False, default="student", index=True)
    email_verified = db.Column(db.Boolean, nullable=False, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    last_login = db.Column(db.DateTime(timezone=True), nullable=True)

    # Relationships
    student_profile = db.relationship(
        "StudentProfile", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    recruiter_profile = db.relationship(
        "RecruiterProfile", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    consent_logs = db.relationship(
        "ConsentLog", back_populates="user", cascade="all, delete-orphan"
    )
    resumes = db.relationship("Resume", back_populates="user", cascade="all, delete-orphan")
    ai_setting = db.relationship(
        "AISetting", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )

    def get_id(self) -> str:
        return str(self.user_id)

    def set_password(self, raw_password: str) -> None:
        self.password_hash = _ph.hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        try:
            return _ph.verify(self.password_hash, raw_password)
        except VerifyMismatchError:
            return False


class EmailVerificationToken(TimestampMixin, db.Model):
    """Single-use expiring email verification tokens (stored as SHA-256 hash)."""

    __tablename__ = "email_verification_tokens"

    token_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    used_at = db.Column(db.DateTime(timezone=True), nullable=True)

    user = db.relationship("User")


class PasswordResetToken(TimestampMixin, db.Model):
    """Single-use expiring password reset tokens (stored as SHA-256 hash)."""

    __tablename__ = "password_reset_tokens"

    token_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    used_at = db.Column(db.DateTime(timezone=True), nullable=True)

    user = db.relationship("User")


class StudentProfile(TimestampMixin, db.Model):
    """Academic, contact, links, and eligibility data for a student."""

    __tablename__ = "student_profiles"

    profile_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), unique=True, nullable=False
    )
    college = db.Column(db.String(200), nullable=True)
    degree = db.Column(db.String(100), nullable=True)
    branch = db.Column(db.String(100), nullable=True, index=True)
    graduation_year = db.Column(db.Integer, nullable=True, index=True)
    cgpa = db.Column(db.Numeric(4, 2), nullable=True)
    backlogs = db.Column(db.Integer, nullable=False, default=0)
    phone = db.Column(db.String(30), nullable=True)
    linkedin_url = db.Column(db.String(255), nullable=True)
    github_url = db.Column(db.String(255), nullable=True)
    portfolio_url = db.Column(db.String(255), nullable=True)
    interests = db.Column(db.Text, nullable=True)

    user = db.relationship("User", back_populates="student_profile")

    def completion_percentage(self) -> int:
        """Compute simple profile completeness percentage for dashboard display."""
        fields = [
            self.college,
            self.degree,
            self.branch,
            self.graduation_year,
            self.cgpa,
            self.phone,
            self.linkedin_url,
            self.github_url,
            self.interests,
        ]
        filled = sum(1 for f in fields if f not in (None, ""))
        return int(round((filled / len(fields)) * 100))


class RecruiterProfile(TimestampMixin, db.Model):
    """Company association and designation for optional recruiter accounts."""

    __tablename__ = "recruiter_profiles"

    recruiter_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), unique=True, nullable=False
    )
    company_id = db.Column(
        db.Integer, db.ForeignKey("companies.company_id", ondelete="SET NULL"), nullable=True
    )
    designation = db.Column(db.String(120), nullable=True)

    user = db.relationship("User", back_populates="recruiter_profile")
    company = db.relationship("Company")


class ConsentLog(db.Model):
    """Immutable audit trail of student AI consent grant/withdrawal."""

    __tablename__ = "consent_logs"

    consent_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    purpose = db.Column(db.String(80), nullable=False, default="ai_analysis", index=True)
    policy_version = db.Column(db.String(20), nullable=False)
    granted = db.Column(db.Boolean, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    user = db.relationship("User", back_populates="consent_logs")
