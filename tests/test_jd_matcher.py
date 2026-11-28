from app.extensions import db
from app.models.resumes import Resume, ResumeAnalysis, ResumeSuggestion
from app.services.jd_matcher import (
    compute_weighted_match_score,
    extract_skills_from_text,
    seed_default_skills,
)
from tests.conftest import extract_csrf, login_as


def test_worked_example_weighted_score():
    """Section 7.4 worked example: 5/8 req, 1/4 pref, 1/1 qual, 0.5 exp => 57.5."""
    res = compute_weighted_match_score(
        matched_required=5,
        total_required=8,
        matched_preferred=1,
        total_preferred=4,
        qualifications_met=1,
        total_qualifications=1,
        experience_score=0.5,
    )
    assert res["total_score"] == 57.5
    assert res["band"] == "Developing"
    assert res["basic_skill_match_pct"] == 62.5
    assert "guidance, not a hiring decision" in res["disclaimer"]


def test_weight_redistribution_when_no_preferred_skills():
    res = compute_weighted_match_score(
        matched_required=4,
        total_required=4,
        matched_preferred=0,
        total_preferred=0,
        qualifications_met=1,
        total_qualifications=1,
        experience_score=1.0,
    )
    assert res["total_score"] == 100.0
    assert res["weights"]["preferred"] == 0.0
    assert res["weights"]["required"] == 75.0
    assert "redistributed" in res["redistributed_note"].lower()


def test_synonym_normalisation(app):
    seed_default_skills()
    found = extract_skills_from_text("Built REST APIs using JS, Postgres, and ML models.")
    assert "JavaScript" in found
    assert "PostgreSQL" in found
    assert "Machine Learning" in found
    assert "REST APIs" in found


def test_jd_match_endpoint_and_suggestion_accept_reject(app, client, student_user):
    seed_default_skills()
    resume = Resume(
        user_id=student_user.user_id,
        title="Backend Resume",
        source="uploaded",
        parsed_text="Skills: Python, JS, SQL. Projects: Built a Flask web app.",
    )
    db.session.add(resume)
    db.session.flush()

    analysis = ResumeAnalysis(
        resume_id=resume.resume_id,
        analysis_type="jd_match",
        summary="Good start",
        feedback_json={},
        model_name="gemini-2.5-flash",
    )
    db.session.add(analysis)
    db.session.flush()

    sug = ResumeSuggestion(
        analysis_id=analysis.analysis_id,
        section="Projects",
        original_text="Built a Flask web app.",
        suggested_text="Built a Flask web app with REST APIs and SQL.",
        reason="Highlights REST APIs and SQL.",
        priority=1,
    )
    db.session.add(sug)
    db.session.commit()

    login_as(client, "alice@example.edu", "StrongPass123!")
    csrf = extract_csrf(client.get("/jd-optimizer").data)

    # Empty JD rejected
    empty_resp = client.post(
        "/analysis/jd-match",
        json={"resume_id": resume.resume_id, "jd_text": "   "},
        headers={"X-CSRFToken": csrf},
    )
    assert empty_resp.status_code == 400

    # Valid JD match
    match_resp = client.post(
        "/analysis/jd-match",
        json={
            "resume_id": resume.resume_id,
            "role": "Backend Intern",
            "jd_text": "Required: Python, JavaScript, Docker, REST APIs. Preferred: Redis.",
        },
        headers={"X-CSRFToken": csrf},
    )
    assert match_resp.status_code == 200
    payload = match_resp.get_json()
    matched_names = {s["canonical_name"] for s in payload["breakdown"]["matched_required"]}
    not_found_names = {s["canonical_name"] for s in payload["breakdown"]["not_found_required"]}
    assert "Python" in matched_names
    assert "JavaScript" in matched_names
    assert "Docker" in not_found_names

    # Accept suggestion
    acc = client.post(
        f"/suggestions/{sug.suggestion_id}/accept",
        headers={"X-CSRFToken": csrf},
    )
    assert acc.status_code == 200
    assert acc.get_json()["status"] == "accepted"
    assert "REST APIs" in acc.get_json()["optimized_text"]

    # Reject suggestion
    rej = client.post(
        f"/suggestions/{sug.suggestion_id}/reject",
        headers={"X-CSRFToken": csrf},
    )
    assert rej.status_code == 200
    assert rej.get_json()["status"] == "rejected"
