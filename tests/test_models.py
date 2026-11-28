import pytest
from sqlalchemy.exc import IntegrityError
from app.extensions import db
from app.models.jobs import Application, Company, InternshipJob


def test_unique_application_per_student_per_job(app, student_user):
    company = Company(company_name="Acme Corp")
    db.session.add(company)
    db.session.flush()

    job = InternshipJob(company_id=company.company_id, title="Backend Intern")
    db.session.add(job)
    db.session.flush()

    first = Application(user_id=student_user.user_id, job_id=job.job_id, status="Applied")
    db.session.add(first)
    db.session.commit()

    duplicate = Application(user_id=student_user.user_id, job_id=job.job_id, status="Applied")
    db.session.add(duplicate)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()
