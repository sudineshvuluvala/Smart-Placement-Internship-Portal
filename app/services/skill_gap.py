from typing import Any
from app.extensions import db
from app.models.learning import LearningResource, LearningRoadmap, SkillGapReport
from app.models.skills import SkillMaster
from app.services.jd_matcher import seed_default_skills

CATEGORY_LABELS = {
    "technical": "Technical Skills",
    "tool": "Tools & Platforms",
    "concept": "Core Concepts",
    "soft": "Communication & Workplace Skills",
}

DEFAULT_RESOURCES: list[tuple[str, str, str, str, str]] = [
    ("Python", "Official Python Tutorial", "Python.org", "https://docs.python.org/3/tutorial/", "beginner"),
    ("JavaScript", "MDN JavaScript Guide", "MDN Web Docs", "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide", "beginner"),
    ("SQL", "SQLBolt Interactive Lessons", "SQLBolt", "https://sqlbolt.com/", "beginner"),
    ("PostgreSQL", "PostgreSQL Tutorial", "PostgreSQL", "https://www.postgresql.org/docs/current/tutorial.html", "intermediate"),
    ("MySQL", "MySQL Getting Started", "MySQL Docs", "https://dev.mysql.com/doc/mysql-getting-started/en/", "beginner"),
    ("Flask", "Flask Official Quickstart", "Pallets", "https://flask.palletsprojects.com/en/stable/quickstart/", "beginner"),
    ("Docker", "Docker Get Started Guide", "Docker", "https://docs.docker.com/get-started/", "beginner"),
    ("Git", "Pro Git Book", "Git SCM", "https://git-scm.com/book/en/v2", "beginner"),
    ("Redis", "Redis University / Quickstart", "Redis", "https://redis.io/docs/latest/develop/", "intermediate"),
    ("REST APIs", "RESTful API Design Guide", "MDN / HTTP", "https://developer.mozilla.org/en-US/docs/Web/HTTP/Overview", "beginner"),
    ("Machine Learning", "Google Machine Learning Crash Course", "Google", "https://developers.google.com/machine-learning/crash-course", "intermediate"),
    ("Unit Testing", "pytest Getting Started", "pytest", "https://docs.pytest.org/en/stable/getting-started.html", "beginner"),
]


def seed_default_learning_resources() -> None:
    """Ensure default curated learning resources exist for core skills."""
    if SkillMaster.query.count() == 0:
        seed_default_skills()

    for skill_name, title, provider, url, level in DEFAULT_RESOURCES:
        skill = SkillMaster.query.filter_by(canonical_name=skill_name).first()
        if not skill:
            continue
        exists = LearningResource.query.filter_by(skill_id=skill.skill_id, title=title).first()
        if not exists:
            db.session.add(
                LearningResource(
                    skill_id=skill.skill_id,
                    title=title,
                    provider=provider,
                    resource_url=url,
                    level=level,
                    active=True,
                )
            )
    db.session.commit()


def group_gaps_by_category(gaps_json: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Group not-found skills into technical, tool, concept, and soft categories."""
    grouped: dict[str, list[dict[str, Any]]] = {
        "technical": [],
        "tool": [],
        "concept": [],
        "soft": [],
    }
    seen: set[int] = set()
    for importance, key in (("required", "not_found_required"), ("preferred", "not_found_preferred")):
        for item in gaps_json.get(key, []):
            sid = item.get("skill_id")
            if sid in seen:
                continue
            seen.add(sid)
            cat = item.get("category", "technical")
            if cat not in grouped:
                cat = "technical"
            grouped[cat].append({**item, "importance": importance})
    return grouped


def plain_language_explanation(breakdown: dict[str, Any]) -> str:
    """Generate a clear, non-technical explanation of the weighted match score."""
    comp = breakdown.get("components", {})
    req = comp.get("required", {})
    pref = comp.get("preferred", {})
    qual = comp.get("qualifications", {})
    exp = comp.get("experience", {})
    total = breakdown.get("total_score", 0)
    band = breakdown.get("band", "Early stage")

    parts = [
        f"Your resume-to-JD coverage score is {total}% ({band}).",
        f"Required skills matched: {req.get('matched', 0)} of {req.get('total', 0)} ({req.get('points', 0)} pts).",
    ]
    if pref.get("total", 0) > 0:
        parts.append(
            f"Preferred skills matched: {pref.get('matched', 0)} of {pref.get('total', 0)} ({pref.get('points', 0)} pts)."
        )
    elif breakdown.get("redistributed_note"):
        parts.append(breakdown["redistributed_note"])

    parts.append(
        f"Qualifications met: {qual.get('matched', 0)} of {qual.get('total', 0)} ({qual.get('points', 0)} pts). "
        f"Experience signal: {exp.get('score', 0)} ({exp.get('points', 0)} pts)."
    )
    parts.append(
        "Unmatched items are labelled 'not found in resume'—if you already have a skill, confirm it below to update your score."
    )
    return " ".join(parts)


def build_or_update_roadmap(report: SkillGapReport, weeks: int = 4) -> LearningRoadmap:
    """Create or refresh an ordered, time-boxed learning roadmap from missing skills."""
    if LearningResource.query.count() == 0:
        seed_default_learning_resources()

    gaps = report.gaps_json or {}
    ordered_skills = list(gaps.get("not_found_required", [])) + list(
        gaps.get("not_found_preferred", [])
    )

    plan: list[dict[str, Any]] = [{"week": w, "items": []} for w in range(1, weeks + 1)]
    if ordered_skills:
        for idx, skill_item in enumerate(ordered_skills):
            week_idx = idx % weeks
            sid = skill_item["skill_id"]
            resources = LearningResource.query.filter_by(skill_id=sid, active=True).all()
            plan[week_idx]["items"].append(
                {
                    "skill_id": sid,
                    "skill_name": skill_item["canonical_name"],
                    "category": skill_item.get("category", "technical"),
                    "resources": [
                        {
                            "resource_id": r.resource_id,
                            "title": r.title,
                            "provider": r.provider or "",
                            "url": r.resource_url,
                            "level": r.level,
                        }
                        for r in resources
                    ],
                }
            )

    roadmap = report.roadmap
    if not roadmap:
        roadmap = LearningRoadmap(report_id=report.report_id, plan_json=plan, weeks=weeks)
        db.session.add(roadmap)
    else:
        roadmap.plan_json = plan
        roadmap.weeks = weeks
    db.session.commit()
    return roadmap
