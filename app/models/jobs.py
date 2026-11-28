from app.extensions import db
from app.models.base import TimestampMixin, utcnow


class Company(TimestampMixin, db.Model):
    """Employer / organisation records."""

    __tablename__ = "companies"

    company_id = db.Column(db.Integer, primary_key=True)
    company_name = db.Column(db.String(200), unique=True, nullable=False, index=True)
    website = db.Column(db.String(255), nullable=True)
    description = db.Column(db.Text, nullable=True)

    jobs = db.relationship("InternshipJob", back_populates="company", cascade="all, delete-orphan")


class InternshipJob(TimestampMixin, db.Model):
    """Placement and internship openings with eligibility criteria."""

    __tablename__ = "internships_jobs"

    job_id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(
        db.Integer, db.ForeignKey("companies.company_id", ondelete="CASCADE"), nullable=False, index=True
    )
    title = db.Column(db.String(200), nullable=False, index=True)
    type = db.Column(db.String(40), nullable=False, default="internship")  # internship/placement
    location = db.Column(db.String(150), nullable=True)
    requirements = db.Column(db.Text, nullable=True)
    deadline = db.Column(db.DateTime(timezone=True), nullable=True, index=True)
    status = db.Column(db.String(30), nullable=False, default="open", index=True)  # open/closed
    min_cgpa = db.Column(db.Numeric(4, 2), nullable=False, default=0.0)
    max_backlogs = db.Column(db.Integer, nullable=False, default=0)
    allowed_branches = db.Column(db.JSON, nullable=True)  # list of branch names or empty
    graduation_year = db.Column(db.Integer, nullable=True)
    apply_url = db.Column(db.String(500), nullable=True)

    company = db.relationship("Company", back_populates="jobs")
    job_descriptions = db.relationship("JobDescription", back_populates="job")


class JobDescription(TimestampMixin, db.Model):
    """Portal-linked or student-pasted job descriptions."""

    __tablename__ = "job_descriptions"

    jd_id = db.Column(db.Integer, primary_key=True)
    job_id = db.Column(
        db.Integer,
        db.ForeignKey("internships_jobs.job_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    role = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    source = db.Column(db.String(20), nullable=False, default="pasted")  # portal/pasted

    job = db.relationship("InternshipJob", back_populates="job_descriptions")
    job_skills = db.relationship("JobSkill", back_populates="jd", cascade="all, delete-orphan")


class JobSkill(TimestampMixin, db.Model):
    """Normalised required/preferred skills extracted from a JD."""

    __tablename__ = "job_skills"
    __table_args__ = (db.UniqueConstraint("jd_id", "skill_id", name="uq_jd_skill"),)

    id = db.Column(db.Integer, primary_key=True)
    jd_id = db.Column(
        db.Integer,
        db.ForeignKey("job_descriptions.jd_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    skill_id = db.Column(
        db.Integer,
        db.ForeignKey("skills_master.skill_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    importance = db.Column(db.String(20), nullable=False, default="required")  # required/preferred

    jd = db.relationship("JobDescription", back_populates="job_skills")
    skill = db.relationship("SkillMaster")


class Application(TimestampMixin, db.Model):
    """Student job applications; one application per student per job."""

    __tablename__ = "applications"
    __table_args__ = (db.UniqueConstraint("user_id", "job_id", name="uq_user_job"),)

    application_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id = db.Column(
        db.Integer,
        db.ForeignKey("internships_jobs.job_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    resume_id = db.Column(
        db.Integer, db.ForeignKey("resumes.resume_id", ondelete="SET NULL"), nullable=True
    )
    status = db.Column(db.String(30), nullable=False, default="Saved", index=True)
    applied_at = db.Column(db.DateTime(timezone=True), nullable=True)

    user = db.relationship("User")
    job = db.relationship("InternshipJob")
    resume = db.relationship("Resume")
    history = db.relationship(
        "ApplicationStatusHistory", back_populates="application", cascade="all, delete-orphan"
    )


class ApplicationStatusHistory(db.Model):
    """Timeline of status transitions for an application."""

    __tablename__ = "application_status_history"

    id = db.Column(db.Integer, primary_key=True)
    application_id = db.Column(
        db.Integer,
        db.ForeignKey("applications.application_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    old_status = db.Column(db.String(30), nullable=True)
    new_status = db.Column(db.String(30), nullable=False)
    changed_by = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True
    )
    changed_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    application = db.relationship("Application", back_populates="history")
