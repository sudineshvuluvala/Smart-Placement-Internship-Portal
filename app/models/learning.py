from app.extensions import db
from app.models.base import TimestampMixin


class SkillGapReport(TimestampMixin, db.Model):
    """Weighted JD match score and categorised skill-gap breakdown."""

    __tablename__ = "skill_gap_reports"

    report_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    resume_id = db.Column(
        db.Integer, db.ForeignKey("resumes.resume_id", ondelete="CASCADE"), nullable=False, index=True
    )
    jd_id = db.Column(
        db.Integer,
        db.ForeignKey("job_descriptions.jd_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    match_score = db.Column(db.Numeric(5, 2), nullable=False, default=0.0)
    score_breakdown_json = db.Column(db.JSON, nullable=False, default=dict)
    gaps_json = db.Column(db.JSON, nullable=False, default=dict)

    roadmap = db.relationship(
        "LearningRoadmap", back_populates="report", uselist=False, cascade="all, delete-orphan"
    )


class LearningResource(TimestampMixin, db.Model):
    """Admin-curated learning resources mapped to skills."""

    __tablename__ = "learning_resources"

    resource_id = db.Column(db.Integer, primary_key=True)
    skill_id = db.Column(
        db.Integer,
        db.ForeignKey("skills_master.skill_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title = db.Column(db.String(200), nullable=False)
    provider = db.Column(db.String(120), nullable=True)
    resource_url = db.Column(db.String(500), nullable=False)
    level = db.Column(db.String(40), nullable=False, default="beginner")
    active = db.Column(db.Boolean, nullable=False, default=True)

    skill = db.relationship("SkillMaster")


class LearningRoadmap(TimestampMixin, db.Model):
    """Time-boxed study plan generated from a skill-gap report."""

    __tablename__ = "learning_roadmaps"

    roadmap_id = db.Column(db.Integer, primary_key=True)
    report_id = db.Column(
        db.Integer,
        db.ForeignKey("skill_gap_reports.report_id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    plan_json = db.Column(db.JSON, nullable=False, default=list)
    weeks = db.Column(db.Integer, nullable=False, default=4)

    report = db.relationship("SkillGapReport", back_populates="roadmap")


class StudentLearningProgress(TimestampMixin, db.Model):
    """Tracks student completion of curated learning resources."""

    __tablename__ = "student_learning_progress"
    __table_args__ = (db.UniqueConstraint("user_id", "resource_id", name="uq_user_resource"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    resource_id = db.Column(
        db.Integer,
        db.ForeignKey("learning_resources.resource_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status = db.Column(db.String(30), nullable=False, default="not_started")
    started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)


class InterviewSession(TimestampMixin, db.Model):
    """Mock interview questions, student answers, and advisory feedback."""

    __tablename__ = "interview_sessions"

    session_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    jd_id = db.Column(
        db.Integer,
        db.ForeignKey("job_descriptions.jd_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    qa_json = db.Column(db.JSON, nullable=False, default=list)
    feedback_json = db.Column(db.JSON, nullable=True)
