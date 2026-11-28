from app.extensions import db
from app.models.base import TimestampMixin


class ResumeTemplate(TimestampMixin, db.Model):
    """ATS-safe resume builder templates."""

    __tablename__ = "resume_templates"

    template_id = db.Column(db.Integer, primary_key=True)
    template_name = db.Column(db.String(100), unique=True, nullable=False)
    layout_config = db.Column(db.JSON, nullable=False, default=dict)
    active = db.Column(db.Boolean, nullable=False, default=True)


class Resume(TimestampMixin, db.Model):
    """Uploaded or builder-created resume versions owned by a student."""

    __tablename__ = "resumes"

    resume_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    title = db.Column(db.String(150), nullable=False)
    source = db.Column(db.String(20), nullable=False, default="uploaded")  # built/uploaded
    file_path = db.Column(db.String(500), nullable=True)
    parsed_text = db.Column(db.Text, nullable=True)
    content_json = db.Column(db.JSON, nullable=True)
    version = db.Column(db.Integer, nullable=False, default=1)

    user = db.relationship("User", back_populates="resumes")
    analyses = db.relationship(
        "ResumeAnalysis", back_populates="resume", cascade="all, delete-orphan"
    )
    ats_checks = db.relationship(
        "ATSCheck", back_populates="resume", cascade="all, delete-orphan"
    )


class ResumeAnalysis(TimestampMixin, db.Model):
    """Structured Gemini AI feedback stored for a resume."""

    __tablename__ = "resume_analysis"

    analysis_id = db.Column(db.Integer, primary_key=True)
    resume_id = db.Column(
        db.Integer, db.ForeignKey("resumes.resume_id", ondelete="CASCADE"), nullable=False, index=True
    )
    analysis_type = db.Column(db.String(40), nullable=False, default="general")
    summary = db.Column(db.Text, nullable=True)
    feedback_json = db.Column(db.JSON, nullable=False, default=dict)
    section_scores_json = db.Column(db.JSON, nullable=True)
    model_name = db.Column(db.String(80), nullable=False)

    resume = db.relationship("Resume", back_populates="analyses")
    suggestions = db.relationship(
        "ResumeSuggestion", back_populates="analysis", cascade="all, delete-orphan"
    )


class ResumeSuggestion(TimestampMixin, db.Model):
    """Individual truthful AI edit suggestions with student accept/reject status."""

    __tablename__ = "resume_suggestions"

    suggestion_id = db.Column(db.Integer, primary_key=True)
    analysis_id = db.Column(
        db.Integer,
        db.ForeignKey("resume_analysis.analysis_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    section = db.Column(db.String(80), nullable=False)
    original_text = db.Column(db.Text, nullable=True)
    suggested_text = db.Column(db.Text, nullable=False)
    reason = db.Column(db.Text, nullable=True)
    priority = db.Column(db.Integer, nullable=False, default=1)
    status = db.Column(
        db.String(20), nullable=False, default="pending", index=True
    )  # pending/accepted/rejected
    decided_at = db.Column(db.DateTime(timezone=True), nullable=True)

    analysis = db.relationship("ResumeAnalysis", back_populates="suggestions")


class ATSCheck(TimestampMixin, db.Model):
    """ATS-friendliness guidance check results."""

    __tablename__ = "ats_checks"

    check_id = db.Column(db.Integer, primary_key=True)
    resume_id = db.Column(
        db.Integer, db.ForeignKey("resumes.resume_id", ondelete="CASCADE"), nullable=False, index=True
    )
    score = db.Column(db.Integer, nullable=False, default=0)
    findings_json = db.Column(db.JSON, nullable=False, default=list)

    resume = db.relationship("Resume", back_populates="ats_checks")


class CoverLetter(TimestampMixin, db.Model):
    """Student-approved cover letters generated from verified facts."""

    __tablename__ = "cover_letters"

    letter_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    jd_id = db.Column(
        db.Integer,
        db.ForeignKey("job_descriptions.jd_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    content = db.Column(db.Text, nullable=False)
