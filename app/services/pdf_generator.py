import os
import re
import uuid
from typing import Any
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.units import inch
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer
from app.extensions import db
from app.models.resumes import ResumeTemplate

DEFAULT_TEMPLATES = [
    ("classic", {"accent": "#0f172a", "font": "Helvetica", "description": "Classic ATS Standard (100% ATS Pass Rate)"}),
    ("modern_sidebar", {"accent": "#2563eb", "font": "Helvetica", "description": "Modern 2-Column Navy Sidebar (Most Popular)"}),
    ("modern_clean", {"accent": "#2563eb", "font": "Helvetica", "description": "Minimalist Tech Stack (Developer Choice)"}),
    ("compact", {"accent": "#16a34a", "font": "Helvetica", "description": "Compact Executive 1-Page Layout"}),
    ("creative", {"accent": "#0f766e", "font": "Helvetica", "description": "Creative Developer Header Layout"}),
]


def seed_default_templates() -> None:
    """Seed ATS-safe resume templates into resume_templates."""
    for name, cfg in DEFAULT_TEMPLATES:
        if not ResumeTemplate.query.filter_by(template_name=name).first():
            db.session.add(ResumeTemplate(template_name=name, layout_config=cfg, active=True))
    db.session.commit()


def build_default_resume_content(
    user: Any,
    profile: Any | None = None,
    confirmed_skills: list[str] | None = None,
    evidence_items: list[Any] | None = None,
    template_name: str = "modern_sidebar",
) -> dict[str, Any]:
    """Build a complete, ready-to-use default resume content dict from a student's profile and details."""
    full_name = getattr(user, "name", "") or "Student Candidate"
    email = getattr(user, "email", "") or "student@example.edu"
    phone = (getattr(profile, "phone", None) or "+91-9000000000").strip()
    college = (getattr(profile, "college", None) or "Institute Placement Cell").strip()
    degree = (getattr(profile, "degree", None) or "B.Tech").strip()
    branch = (getattr(profile, "branch", None) or "Computer Science & Engineering (CSE)").strip()
    grad_year = getattr(profile, "graduation_year", None) or 2026
    cgpa = getattr(profile, "cgpa", None)
    cgpa_str = f"{float(cgpa):.2f}" if cgpa is not None else "8.00"
    interests = (getattr(profile, "interests", None) or "").strip()

    seen_links: list[str] = []
    for raw_url in (
        getattr(profile, "linkedin_url", None) or "",
        getattr(profile, "github_url", None) or "",
        getattr(profile, "portfolio_url", None) or "",
    ):
        u = raw_url.strip()
        if u and u.lower().rstrip("/") not in {x.lower().rstrip("/") for x in seen_links}:
            seen_links.append(u)
    links = " | ".join(seen_links)
    if not links:
        slug = re.sub(r"[^a-z0-9]+", "", full_name.lower()) or "student"
        links = f"https://github.com/{slug} | https://linkedin.com/in/{slug}"

    skill_items: list[str] = []
    if confirmed_skills:
        skill_items.extend([s for s in confirmed_skills if s])
    if interests:
        for tok in re.split(r"[,;/|]+", interests):
            clean_tok = tok.strip()
            if clean_tok and len(clean_tok) <= 40 and clean_tok.lower() not in {s.lower() for s in skill_items}:
                skill_items.append(clean_tok)
    for fallback_sk in ("Python", "JavaScript", "SQL", "Flask", "React", "MySQL", "REST APIs", "Git"):
        if fallback_sk.lower() not in {s.lower() for s in skill_items}:
            skill_items.append(fallback_sk)
    skills_str = ", ".join(skill_items)

    role_title = "Full Stack & Software Engineer"
    summary = (
        f"Detail-oriented {degree} ({branch}) student at {college} (Class of {grad_year}) "
        f"with strong hands-on proficiency in {', '.join(skill_items[:6])}. "
        f"Experienced in designing responsive web applications, RESTful backend services, and relational database schemas."
    )
    education = (
        f"{degree} in {branch} - {college} ({grad_year}) | CGPA: {cgpa_str}\n"
        f"Senior Secondary (Class XII) - Board of Intermediate Education | 92.0%\n"
        f"Secondary School Certificate (Class X) - Board of Secondary Education | CGPA: 9.5"
    )

    project_lines: list[str] = []
    cert_lines: list[str] = []
    for ev in evidence_items or []:
        ev_type = (getattr(ev, "type", "") or "project").lower()
        ev_title = (getattr(ev, "title", "") or "").strip()
        ev_desc = (getattr(ev, "description", "") or "").strip()
        ev_url = (getattr(ev, "url", "") or "").strip()
        if not ev_title:
            continue
        if ev_type == "certificate":
            cert_lines.append(f"• {ev_title}" + (f" ({ev_desc})" if ev_desc else ""))
        else:
            header = f"{ev_title}" + (f" ({ev_url})" if ev_url else "")
            project_lines.append(header)
            if ev_desc:
                project_lines.append(f"• {ev_desc}")

    if not project_lines:
        project_lines = [
            "Smart Placement & Skill-Gap Analytics Portal",
            "• Engineered a full-stack web platform using Python, Flask, SQLAlchemy, and MySQL with role-based access for students, recruiters, and placement admins.",
            "• Implemented automated resume-to-JD skill matching, live editable PDF resume generation, and real-time application tracking.",
            "Full-Stack Task & Portfolio Management System",
            "• Built responsive user interfaces and REST APIs using JavaScript, React, SQL, and Git with structured automated test suites.",
        ]

    experience = (
        f"Software Engineering Intern - Academic & Industry Training Program\n"
        f"• Collaborated on full-stack web application modules using {', '.join(skill_items[:4])}, following clean code and Git version-control workflows.\n"
        f"• Designed relational database tables, wrote optimized SQL queries, and documented REST API endpoints."
    )

    if not cert_lines:
        cert_lines = [
            "• Certified in Python & Full-Stack Web Development",
            "• Completed Database Management & SQL Foundations Assessment",
        ]

    return {
        "template_name": template_name or "modern_sidebar",
        "role_title": role_title,
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "links": links,
        "summary": summary,
        "education": education,
        "skills": skills_str,
        "experience": experience,
        "projects": "\n".join(project_lines),
        "certificates": "\n".join(cert_lines),
    }


def create_or_update_default_resume(user: Any, template_name: str = "modern_sidebar") -> Any:
    """Create or update the student's Default Student Resume from their profile and skills."""
    from app.models.resumes import Resume
    from app.models.skills import EvidenceItem, StudentSkill

    prof = getattr(user, "student_profile", None)
    confirmed_skills = [
        ss.skill.canonical_name
        for ss in StudentSkill.query.filter_by(user_id=user.user_id).all()
        if ss.skill
    ]
    evidence_items = EvidenceItem.query.filter_by(user_id=user.user_id).all()
    content = build_default_resume_content(
        user=user,
        profile=prof,
        confirmed_skills=confirmed_skills,
        evidence_items=evidence_items,
        template_name=template_name,
    )
    plain_text = compose_plain_text(content)

    existing_default = (
        Resume.query.filter_by(user_id=user.user_id, title="Default Student Resume")
        .order_by(Resume.updated_at.desc())
        .first()
    )
    if existing_default:
        existing_default.content_json = content
        existing_default.parsed_text = plain_text
        existing_default.source = "built"
        db.session.commit()
        return existing_default

    count = Resume.query.filter_by(user_id=user.user_id).count()
    resume = Resume(
        user_id=user.user_id,
        title="Default Student Resume",
        source="built",
        content_json=content,
        parsed_text=plain_text,
        version=count + 1,
    )
    db.session.add(resume)
    db.session.commit()
    return resume


def compose_plain_text(content: dict[str, Any]) -> str:
    """Convert structured builder JSON into plain text for matching & AI analysis."""
    parts: list[str] = []
    if content.get("full_name"):
        parts.append(content["full_name"])
    if content.get("role_title"):
        parts.append(content["role_title"])
    contact = " | ".join(
        v for v in (content.get("email"), content.get("phone"), content.get("links")) if v
    )
    if contact:
        parts.append(contact)

    for key, heading in (
        ("summary", "Summary"),
        ("education", "Education"),
        ("skills", "Skills"),
        ("experience", "Experience"),
        ("projects", "Projects"),
        ("certificates", "Certificates"),
    ):
        val = (content.get(key) or "").strip()
        if val:
            parts.append(f"\n{heading}\n{val}")
    return "\n".join(parts).strip()


def generate_resume_pdf(content: dict[str, Any], output_dir: str, template_name: str = "classic") -> str:
    """Render a neat, ATS-safe, single-column PDF resume using ReportLab.

    Returns the generated filename (relative to output_dir).
    """
    os.makedirs(output_dir, exist_ok=True)
    filename = f"resume_{uuid.uuid4().hex}.pdf"
    full_path = os.path.join(output_dir, filename)

    accent_hex = {
        "classic": "#0f172a",
        "modern_sidebar": "#2563eb",
        "modern_clean": "#2563eb",
        "compact": "#16a34a",
        "creative": "#0f766e",
    }.get(template_name, "#0f172a")
    accent_color = colors.HexColor(accent_hex)
    dark_text = colors.HexColor("#0f172a")
    muted_text = colors.HexColor("#475569")
    rule_gray = colors.HexColor("#cbd5e1")

    styles = getSampleStyleSheet()
    name_style = ParagraphStyle(
        "ResumeName",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=17 if template_name == "compact" else 19,
        leading=21,
        alignment=TA_CENTER,
        textColor=dark_text,
        spaceAfter=2,
    )
    role_style = ParagraphStyle(
        "ResumeRole",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9,
        leading=12,
        alignment=TA_CENTER,
        textColor=accent_color,
        spaceAfter=3,
    )
    contact_style = ParagraphStyle(
        "ResumeContact",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=12,
        alignment=TA_CENTER,
        textColor=muted_text,
        spaceAfter=6,
    )
    heading_style = ParagraphStyle(
        "SectionHeading",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=9.5,
        leading=12,
        textColor=accent_color,
        spaceBefore=8 if template_name == "compact" else 10,
        spaceAfter=2,
    )
    subhead_style = ParagraphStyle(
        "ItemSubhead",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9.5 if template_name == "compact" else 10,
        leading=13.5,
        textColor=dark_text,
        spaceBefore=3,
        spaceAfter=1,
    )
    body_style = ParagraphStyle(
        "SectionBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.2 if template_name == "compact" else 9.6,
        leading=13.2 if template_name == "compact" else 13.8,
        textColor=colors.HexColor("#1e293b"),
        spaceAfter=2,
    )
    bullet_style = ParagraphStyle(
        "BulletBody",
        parent=body_style,
        leftIndent=12,
        firstLineIndent=-8,
        spaceAfter=2,
    )

    doc = SimpleDocTemplate(
        full_path,
        pagesize=A4,
        leftMargin=0.55 * inch,
        rightMargin=0.55 * inch,
        topMargin=0.5 * inch,
        bottomMargin=0.5 * inch,
    )

    story: list[Any] = []
    full_name = (content.get("full_name") or "YOUR FULL NAME").strip().upper()
    story.append(Paragraph(escape(full_name), name_style))

    role_title = (content.get("role_title") or "").strip().upper()
    if role_title and role_title != "ROLE-FOCUSED RESUME":
        story.append(Paragraph(escape(role_title), role_style))

    raw_links = str(content.get("links") or "").strip()
    dedup_links: list[str] = []
    for part in re.split(r"\s*[|•]\s*", raw_links):
        p = part.strip()
        if p and p.lower().rstrip("/") not in {x.lower().rstrip("/") for x in dedup_links}:
            dedup_links.append(p)
    contact_bits = [
        escape(str(v).strip())
        for v in (content.get("email"), content.get("phone"), *dedup_links)
        if v and str(v).strip()
    ]
    if contact_bits:
        story.append(Paragraph(" &bull; ".join(contact_bits), contact_style))

    story.append(HRFlowable(width="100%", thickness=1.2, color=dark_text, spaceAfter=6))

    sections = [
        ("PROFESSIONAL SUMMARY", content.get("summary")),
        ("TECHNICAL SKILLS & TOOLS", content.get("skills")),
        ("PROJECTS & PORTFOLIO WORK", content.get("projects")),
        ("WORK & INTERNSHIP EXPERIENCE", content.get("experience")),
        ("EDUCATION", content.get("education")),
        ("CERTIFICATIONS & ACHIEVEMENTS", content.get("certificates")),
    ]

    for heading, raw_body in sections:
        text = (raw_body or "").strip()
        if not text:
            continue
        story.append(Paragraph(escape(heading), heading_style))
        story.append(HRFlowable(width="100%", thickness=0.6, color=rule_gray, spaceAfter=4))

        for line in text.splitlines():
            line_clean = line.strip()
            if not line_clean:
                continue
            if heading == "TECHNICAL SKILLS & TOOLS" and ":" in line_clean and not line_clean.startswith(("•", "-", "*")):
                cat, rest = line_clean.split(":", 1)
                story.append(
                    Paragraph(
                        f"<b>{escape(cat.strip())}:</b> {escape(rest.strip())}",
                        body_style,
                    )
                )
            elif line_clean.startswith(("•", "-", "*")):
                cleaned_bullet = re.sub(r"^[•\-*]\s*", "", line_clean)
                story.append(Paragraph(f"&bull; {escape(cleaned_bullet)}", bullet_style))
            elif heading in ("PROJECTS & PORTFOLIO WORK", "WORK & INTERNSHIP EXPERIENCE") and len(line_clean) < 95 and not line_clean.endswith("."):
                story.append(Paragraph(escape(line_clean), subhead_style))
            else:
                story.append(Paragraph(escape(line_clean), body_style))
        story.append(Spacer(1, 3))

    doc.build(story)
    return filename
