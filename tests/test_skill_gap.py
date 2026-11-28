from app.extensions import db
from app.models.learning import LearningResource, LearningRoadmap, StudentLearningProgress
from app.models.resumes import Resume
from app.models.skills import SkillMaster, StudentSkill
from app.services.jd_matcher import seed_default_skills
from app.services.skill_gap import seed_default_learning_resources
from tests.conftest import extract_csrf, login_as


def test_skill_gap_report_roadmap_confirm_and_progress(app, client, student_user):
    seed_default_skills()
    seed_default_learning_resources()

    resume = Resume(
        user_id=student_user.user_id,
        title="Python Resume",
        source="uploaded",
        parsed_text="Skills: Python, SQL. Projects: Built a REST API.",
    )
    db.session.add(resume)
    db.session.commit()

    login_as(client, "alice@example.edu", "StrongPass123!")
    csrf = extract_csrf(client.get("/jd-optimizer").data)

    match_resp = client.post(
        "/analysis/jd-match",
        json={
            "resume_id": resume.resume_id,
            "role": "Backend Intern",
            "jd_text": "Required: Python, Docker, Git, Redis.",
        },
        headers={"X-CSRFToken": csrf},
    )
    assert match_resp.status_code == 200
    data = match_resp.get_json()
    report_id = data["report_id"]
    initial_score = data["match_score"]

    # View skill-gap report & auto-generated 4-week roadmap
    page = client.get(f"/skill-gap/{report_id}")
    assert page.status_code == 200
    assert b"4-Week Roadmap" in page.data
    assert b"Docker" in page.data

    roadmap = LearningRoadmap.query.filter_by(report_id=report_id).first()
    assert roadmap is not None
    assert roadmap.weeks == 4

    # Confirm missing skill ("Docker") -> updates StudentSkill and increases score
    docker_skill = SkillMaster.query.filter_by(canonical_name="Docker").first()
    confirm_resp = client.post(
        f"/skill-gap/{report_id}/confirm-skill",
        json={"skill_id": docker_skill.skill_id},
        headers={"X-CSRFToken": csrf},
    )
    assert confirm_resp.status_code == 200
    confirm_data = confirm_resp.get_json()
    assert confirm_data["confirmed_skill"] == "Docker"
    assert confirm_data["new_match_score"] > initial_score
    assert StudentSkill.query.filter_by(
        user_id=student_user.user_id, skill_id=docker_skill.skill_id, source="confirmed"
    ).first() is not None

    # Track learning progress on a curated resource
    res = LearningResource.query.filter_by(skill_id=docker_skill.skill_id).first()
    prog_resp = client.post(
        f"/learning-progress/{res.resource_id}",
        json={"status": "completed"},
        headers={"X-CSRFToken": csrf},
    )
    assert prog_resp.status_code == 200
    assert prog_resp.get_json()["status"] == "completed"
    prog_row = StudentLearningProgress.query.filter_by(
        user_id=student_user.user_id, resource_id=res.resource_id
    ).first()
    assert prog_row.completed_at is not None
