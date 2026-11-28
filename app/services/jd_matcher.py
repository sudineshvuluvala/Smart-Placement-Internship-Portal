import re
from typing import Any
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from app.extensions import db
from app.models.skills import SkillMaster, SkillSynonym

DEFAULT_SKILLS: list[tuple[str, str, list[str]]] = [
    ("Python", "technical", ["py", "python3"]),
    ("JavaScript", "technical", ["js", "ecmascript", "es6"]),
    ("TypeScript", "technical", ["ts"]),
    ("Java", "technical", ["core java"]),
    ("C++", "technical", ["cpp"]),
    ("SQL", "technical", ["structured query language"]),
    ("PostgreSQL", "tool", ["postgres", "psql"]),
    ("MySQL", "tool", ["mysql 8"]),
    ("Flask", "technical", ["flask framework"]),
    ("Django", "technical", ["django rest framework", "drf"]),
    ("React", "technical", ["reactjs", "react.js"]),
    ("Node.js", "technical", ["nodejs", "node"]),
    ("HTML5", "technical", ["html"]),
    ("CSS3", "technical", ["css"]),
    ("Git", "tool", ["github", "gitlab"]),
    ("Docker", "tool", ["docker compose", "containers"]),
    ("Redis", "tool", ["redis cache"]),
    ("Machine Learning", "concept", ["ml"]),
    ("Natural Language Processing", "concept", ["nlp"]),
    ("REST APIs", "concept", ["rest", "restful api", "restful apis"]),
    ("Data Structures & Algorithms", "concept", ["dsa", "data structures", "algorithms"]),
    ("Unit Testing", "concept", ["pytest", "testing"]),
    ("Communication", "soft", ["verbal communication", "written communication"]),
    ("Teamwork", "soft", ["collaboration", "team player"]),
    ("Problem Solving", "soft", ["analytical thinking"]),
]


def seed_default_skills() -> None:
    """Populate baseline skills_master and skill_synonyms if missing."""
    for canonical, category, aliases in DEFAULT_SKILLS:
        skill = SkillMaster.query.filter_by(canonical_name=canonical).first()
        if not skill:
            skill = SkillMaster(canonical_name=canonical, category=category)
            db.session.add(skill)
            db.session.flush()
        for alias in aliases:
            alias_norm = alias.strip().lower()
            if not SkillSynonym.query.filter_by(alias=alias_norm).first():
                db.session.add(SkillSynonym(skill_id=skill.skill_id, alias=alias_norm))
    db.session.commit()


def build_skill_lookup() -> tuple[dict[str, SkillMaster], dict[str, SkillMaster]]:
    """Return (canonical_lower_to_skill, alias_lower_to_skill) maps."""
    skills = SkillMaster.query.all()
    synonyms = SkillSynonym.query.all()
    by_id = {s.skill_id: s for s in skills}
    canonical_map = {s.canonical_name.lower(): s for s in skills}
    alias_map = {syn.alias.lower(): by_id[syn.skill_id] for syn in synonyms if syn.skill_id in by_id}
    return canonical_map, alias_map


def _term_in_text(term: str, text_lower: str) -> bool:
    """Match term with safe boundaries (handling C++, Node.js, etc.)."""
    escaped = re.escape(term.lower())
    pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
    return bool(re.search(pattern, text_lower))


def extract_skills_from_text(text: str) -> dict[str, dict[str, Any]]:
    """Extract and normalise skills from text via skills_master + skill_synonyms."""
    if not text or not text.strip():
        return {}
    canonical_map, alias_map = build_skill_lookup()
    text_lower = text.lower()
    found: dict[str, dict[str, Any]] = {}

    for term, skill in {**alias_map, **canonical_map}.items():
        if _term_in_text(term, text_lower):
            found[skill.canonical_name] = {
                "skill_id": skill.skill_id,
                "canonical_name": skill.canonical_name,
                "category": skill.category,
            }
    return found


def parse_jd_requirements(jd_text: str) -> dict[str, Any]:
    """Split a JD into required skills, preferred skills, qualifications, and experience."""
    lines = [ln.strip() for ln in jd_text.splitlines() if ln.strip()]
    req_lines: list[str] = []
    pref_lines: list[str] = []
    qual_lines: list[str] = []
    current_bucket = "required"

    for line in lines:
        low = line.lower()
        if any(k in low for k in ("preferred", "nice to have", "bonus", "good to have")):
            current_bucket = "preferred"
        elif any(k in low for k in ("qualification", "eligibility", "degree", "b.tech", "b.e")):
            current_bucket = "qualification"
        elif any(k in low for k in ("required", "must have", "skills", "responsibilities")):
            current_bucket = "required"

        if current_bucket == "preferred":
            pref_lines.append(line)
        elif current_bucket == "qualification":
            qual_lines.append(line)
        else:
            req_lines.append(line)

    req_skills = extract_skills_from_text("\n".join(req_lines) or jd_text)
    pref_skills = extract_skills_from_text("\n".join(pref_lines))
    # Avoid counting a skill in both required and preferred
    for name in list(pref_skills.keys()):
        if name in req_skills:
            pref_skills.pop(name, None)

    qualifications: list[str] = []
    jd_lower = jd_text.lower()
    if any(k in jd_lower for k in ("b.tech", "b.e", "bachelor", "degree", "computer science", "cse", "it")):
        qualifications.append("Relevant degree / branch")

    exp_level = "entry"
    if "intern" in jd_lower:
        exp_level = "internship"
    elif re.search(r"\b[2-9]\+?\s+years?\b", jd_lower):
        exp_level = "experienced"

    return {
        "required_skills": list(req_skills.values()),
        "preferred_skills": list(pref_skills.values()),
        "qualifications": qualifications,
        "experience_level": exp_level,
    }


def compute_tfidf_similarity(resume_text: str, jd_text: str) -> float:
    """Secondary TF-IDF cosine similarity (0-100), labelled 'related, not exact'."""
    if not resume_text.strip() or not jd_text.strip():
        return 0.0
    try:
        vec = TfidfVectorizer(stop_words="english")
        mat = vec.fit_transform([resume_text, jd_text])
        sim = float(cosine_similarity(mat[0:1], mat[1:2])[0][0])
        return round(sim * 100, 1)
    except ValueError:
        return 0.0


def score_band(score: float) -> str:
    """Map numeric match score to interpretation band."""
    if score < 40:
        return "Early stage"
    if score < 70:
        return "Developing"
    return "Strong match"


def compute_weighted_match_score(
    matched_required: int,
    total_required: int,
    matched_preferred: int,
    total_preferred: int,
    qualifications_met: int,
    total_qualifications: int,
    experience_score: float,
    weights: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Compute transparent weighted match score with proportional weight redistribution."""
    w = dict(weights or {"required": 60.0, "preferred": 20.0, "qualifications": 10.0, "experience": 10.0})
    redistributed_note = ""

    if total_preferred == 0 and w["preferred"] > 0:
        unused = w["preferred"]
        w["preferred"] = 0.0
        remaining_sum = w["required"] + w["qualifications"] + w["experience"]
        if remaining_sum > 0:
            for k in ("required", "qualifications", "experience"):
                w[k] = round(w[k] + unused * (w[k] / remaining_sum), 2)
        redistributed_note = (
            "No preferred skills were listed in the JD, so the 20% preferred weight was "
            "redistributed proportionally across Required, Qualifications, and Experience."
        )

    req_ratio = (matched_required / total_required) if total_required > 0 else 1.0
    pref_ratio = (matched_preferred / total_preferred) if total_preferred > 0 else 0.0
    qual_ratio = (qualifications_met / total_qualifications) if total_qualifications > 0 else 1.0
    exp_ratio = max(0.0, min(1.0, float(experience_score)))

    req_pts = round(req_ratio * w["required"], 2)
    pref_pts = round(pref_ratio * w["preferred"], 2)
    qual_pts = round(qual_ratio * w["qualifications"], 2)
    exp_pts = round(exp_ratio * w["experience"], 2)
    total_score = round(req_pts + pref_pts + qual_pts + exp_pts, 1)

    basic_skill_match = round(req_ratio * 100, 1) if total_required > 0 else 100.0

    return {
        "total_score": total_score,
        "band": score_band(total_score),
        "basic_skill_match_pct": basic_skill_match,
        "weights": w,
        "components": {
            "required": {"matched": matched_required, "total": total_required, "ratio": round(req_ratio, 3), "points": req_pts},
            "preferred": {"matched": matched_preferred, "total": total_preferred, "ratio": round(pref_ratio, 3), "points": pref_pts},
            "qualifications": {"matched": qualifications_met, "total": total_qualifications, "ratio": round(qual_ratio, 3), "points": qual_pts},
            "experience": {"score": exp_ratio, "points": exp_pts},
        },
        "redistributed_note": redistributed_note,
        "disclaimer": "This score measures resume-to-JD coverage only and is guidance, not a hiring decision.",
    }


def evaluate_resume_against_jd(
    resume_text: str,
    jd_text: str,
    confirmed_skill_names: set[str] | None = None,
    student_has_degree: bool = True,
    weights: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Compare resume text + student-confirmed skills against a JD."""
    confirmed = {s.lower() for s in (confirmed_skill_names or set())}
    resume_skills = extract_skills_from_text(resume_text)
    resume_skill_names_lower = {k.lower() for k in resume_skills.keys()} | confirmed

    parsed_jd = parse_jd_requirements(jd_text)
    req_list = parsed_jd["required_skills"]
    pref_list = parsed_jd["preferred_skills"]

    matched_req = [s for s in req_list if s["canonical_name"].lower() in resume_skill_names_lower]
    not_found_req = [s for s in req_list if s["canonical_name"].lower() not in resume_skill_names_lower]

    matched_pref = [s for s in pref_list if s["canonical_name"].lower() in resume_skill_names_lower]
    not_found_pref = [s for s in pref_list if s["canonical_name"].lower() not in resume_skill_names_lower]

    total_qual = len(parsed_jd["qualifications"])
    qual_met = total_qual if (student_has_degree and total_qual > 0) else 0

    low_res = resume_text.lower()
    if any(k in low_res for k in ("intern", "internship", "software engineer", "worked at")):
        exp_score = 1.0
    elif "project" in low_res:
        exp_score = 0.5
    else:
        exp_score = 0.0

    score_data = compute_weighted_match_score(
        matched_required=len(matched_req),
        total_required=len(req_list),
        matched_preferred=len(matched_pref),
        total_preferred=len(pref_list),
        qualifications_met=qual_met,
        total_qualifications=total_qual,
        experience_score=exp_score,
        weights=weights,
    )
    score_data["tfidf_related_similarity_pct"] = compute_tfidf_similarity(resume_text, jd_text)
    score_data["matched_required"] = matched_req
    score_data["not_found_required"] = not_found_req
    score_data["matched_preferred"] = matched_pref
    score_data["not_found_preferred"] = not_found_pref
    score_data["experience_level"] = parsed_jd["experience_level"]
    return score_data
