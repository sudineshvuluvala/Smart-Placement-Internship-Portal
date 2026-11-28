from app.extensions import db
from app.models.base import TimestampMixin


class SkillMaster(TimestampMixin, db.Model):
    """Canonical skill dictionary grouped by category."""

    __tablename__ = "skills_master"

    skill_id = db.Column(db.Integer, primary_key=True)
    canonical_name = db.Column(db.String(120), unique=True, nullable=False, index=True)
    category = db.Column(db.String(40), nullable=False, index=True)  # technical/tool/concept/soft

    synonyms = db.relationship(
        "SkillSynonym", back_populates="skill", cascade="all, delete-orphan"
    )


class SkillSynonym(TimestampMixin, db.Model):
    """Alias mapping (e.g., JS -> JavaScript) for skill normalisation."""

    __tablename__ = "skill_synonyms"

    synonym_id = db.Column(db.Integer, primary_key=True)
    skill_id = db.Column(
        db.Integer,
        db.ForeignKey("skills_master.skill_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    alias = db.Column(db.String(120), unique=True, nullable=False, index=True)

    skill = db.relationship("SkillMaster", back_populates="synonyms")


class EvidenceItem(TimestampMixin, db.Model):
    """Projects, certificates, or links backing a student's skills."""

    __tablename__ = "evidence_items"

    evidence_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    type = db.Column(db.String(30), nullable=False)  # project/certificate/link
    title = db.Column(db.String(200), nullable=False)
    url = db.Column(db.String(500), nullable=True)
    description = db.Column(db.Text, nullable=True)


class StudentSkill(TimestampMixin, db.Model):
    """Student's declared, resume-extracted, or confirmed skills."""

    __tablename__ = "student_skills"
    __table_args__ = (db.UniqueConstraint("user_id", "skill_id", name="uq_student_skill"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_id = db.Column(
        db.Integer,
        db.ForeignKey("skills_master.skill_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    proficiency = db.Column(db.String(40), nullable=True)
    source = db.Column(db.String(30), nullable=False, default="declared")  # declared/resume/confirmed
    evidence_id = db.Column(
        db.Integer,
        db.ForeignKey("evidence_items.evidence_id", ondelete="SET NULL"),
        nullable=True,
    )

    skill = db.relationship("SkillMaster")
    evidence = db.relationship("EvidenceItem")
