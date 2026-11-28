"""Evaluation script for Section 10.3 & 10.4 (runs real measurements on synthetic samples)."""
import json
import statistics
import time
from types import SimpleNamespace
from app import create_app
from app.extensions import db
from app.services import gemini_service
from app.services.jd_matcher import evaluate_resume_against_jd, seed_default_skills
from app.services.resume_parser import detect_sections

SAMPLE_RESUMES = [
    (
        "Education\nB.Tech CSE 2027\nSkills\nPython, Flask, SQL, Git\nProjects\nBuilt a portal.",
        {"education", "skills", "projects"},
        {"Python", "Flask", "SQL", "Git"},
    ),
    (
        "Summary\nBackend developer\nEducation\nB.E. IT\nSkills\nJavaScript, Node.js, Docker, Redis\nExperience\nSoftware Intern",
        {"summary", "education", "skills", "experience"},
        {"JavaScript", "Node.js", "Docker", "Redis"},
    ),
]


def main() -> None:
    app = create_app("testing")
    with app.app_context():
        db.create_all()
        seed_default_skills()

        # 1. Parsing accuracy
        sec_hits = 0
        sec_total = 0
        skill_hits = 0
        skill_total = 0
        for text, expected_secs, expected_skills in SAMPLE_RESUMES:
            detected = set(detect_sections(text).keys())
            sec_hits += len(expected_secs & detected)
            sec_total += len(expected_secs)

            eval_res = evaluate_resume_against_jd(text, "Required: " + ", ".join(expected_skills))
            matched = {s["canonical_name"] for s in eval_res["matched_required"]}
            skill_hits += len(expected_skills & matched)
            skill_total += len(expected_skills)

        sec_acc = round((sec_hits / sec_total) * 100, 1)
        skill_recall = round((skill_hits / skill_total) * 100, 1)

        # 2. Suggestion truthfulness (unverified metric flagging)
        payload = json.dumps(
            {
                "overall_summary": "Good",
                "strengths": ["Clear"],
                "issues": [],
                "suggestions": [
                    {
                        "section": "Projects",
                        "priority": 1,
                        "original": "Built a portal",
                        "suggested": "Built a portal serving 50000 users",
                        "reason": "Added scale.",
                    }
                ],
                "missing_information": [],
                "section_scores": {},
            }
        )
        validated = gemini_service.validate_analysis_schema(payload, "Built a portal")
        unverified_flagged = validated["suggestions"][0]["needs_student_confirmation"]

        # 3. Performance timing
        client = app.test_client()
        timings_ms = []
        for _ in range(10):
            t0 = time.perf_counter()
            client.get("/health")
            timings_ms.append((time.perf_counter() - t0) * 1000)

        # 4. Fault injection
        faults_handled = 0
        for err_msg in ("429 RESOURCE_EXHAUSTED", "403 API_KEY_INVALID"):
            class _M:
                def generate_content(self, **kw):
                    raise RuntimeError(err_msg)
            try:
                gemini_service.analyze_resume_with_gemini(
                    "Python", "k", "gemini-3.8-flash", client=SimpleNamespace(models=_M())
                )
            except gemini_service.GeminiServiceError:
                faults_handled += 1

        print("\n=== Evaluation Summary (Synthetic Benchmark) ===")
        print(f"| Measure | Result |")
        print(f"|---|---|")
        print(f"| Section detection accuracy | {sec_acc}% ({sec_hits}/{sec_total}) |")
        print(f"| Skill extraction recall | {skill_recall}% ({skill_hits}/{skill_total}) |")
        print(f"| Unverified metric flagged | {unverified_flagged} |")
        print(f"| /health median / max latency | {statistics.median(timings_ms):.2f} ms / {max(timings_ms):.2f} ms |")
        print(f"| Fault injection handled | {faults_handled}/2 |")


if __name__ == "__main__":
    main()
