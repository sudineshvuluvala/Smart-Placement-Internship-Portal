from decimal import Decimal
from app.models.identity import StudentProfile
from app.models.jobs import InternshipJob


def check_student_eligibility(
    profile: StudentProfile | None, job: InternshipJob
) -> tuple[bool, list[str]]:
    """Evaluate CGPA, backlogs, branch, and graduation year rules in plain language."""
    reasons: list[str] = []
    if not profile:
        return False, ["Student profile is incomplete. Please fill in your academic details first."]

    min_cgpa = Decimal(str(job.min_cgpa or 0))
    if profile.cgpa is None:
        reasons.append(f"CGPA is not set in your profile (minimum required: {min_cgpa}).")
    elif Decimal(str(profile.cgpa)) < min_cgpa:
        reasons.append(f"CGPA {profile.cgpa} is below the required minimum of {min_cgpa}.")

    max_backlogs = int(job.max_backlogs or 0)
    if (profile.backlogs or 0) > max_backlogs:
        reasons.append(
            f"Active backlogs ({profile.backlogs}) exceed the maximum allowed ({max_backlogs})."
        )

    allowed_branches: list[str] = [
        str(b).strip().lower() for b in (job.allowed_branches or []) if str(b).strip()
    ]
    if allowed_branches:
        student_branch = (profile.branch or "").strip().lower()
        if not student_branch or student_branch not in allowed_branches:
            reasons.append(
                f"Branch '{profile.branch or 'Not set'}' is not in allowed branches: "
                f"{', '.join(job.allowed_branches)}."
            )

    if job.graduation_year:
        if profile.graduation_year != job.graduation_year:
            reasons.append(
                f"Graduation year ({profile.graduation_year or 'Not set'}) does not match "
                f"required batch ({job.graduation_year})."
            )

    return len(reasons) == 0, reasons
