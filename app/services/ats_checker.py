import os
import re
from typing import Any
import fitz
from app.services.resume_parser import detect_sections

STANDARD_PDF_FONTS = (
    "helvetica",
    "arial",
    "times",
    "calibri",
    "georgia",
    "cambria",
    "garamond",
    "liberation",
    "dejavu",
    "inter",
    "roboto",
    "segoe",
)

ACTION_VERBS = (
    "built",
    "developed",
    "designed",
    "engineered",
    "implemented",
    "created",
    "optimized",
    "automated",
    "deployed",
    "integrated",
    "analyzed",
    "configured",
    "Collaborated",
    "tested",
    "tuned",
    "scored",
    "managed",
    "led",
)


def run_ats_check(parsed_text: str, pdf_path: str | None = None) -> dict[str, Any]:
    """Evaluate ATS-friendliness guidance rules and section-wise quality scores."""
    text = (parsed_text or "").strip()
    sections = detect_sections(text)
    findings: list[dict[str, str]] = []
    score = 100

    # 1. Standard section headings (Education, Skills, Projects, Summary/Experience)
    expected = {"education", "skills", "projects"}
    found_headings = {k for k, v in sections.items() if k != "other" and v.strip()}
    if expected.issubset(found_headings):
        detected_list = sorted(h.title() for h in found_headings)
        findings.append(
            {
                "check": "Standard section headings",
                "result": "pass",
                "detail": f"Detected standard ATS sections: {', '.join(detected_list)}.",
            }
        )
    else:
        missing = sorted(expected - found_headings)
        score -= 15
        findings.append(
            {
                "check": "Standard section headings",
                "result": "warn",
                "detail": f"Missing standard headings: {', '.join(m.title() for m in missing)}.",
            }
        )

    # 2. Tables / multi-column layout heuristic
    multi_col_lines = sum(1 for ln in text.splitlines() if re.search(r"\S\s{6,}\S", ln))
    if multi_col_lines >= 4:
        score -= 10
        findings.append(
            {
                "check": "Tables, columns, text boxes",
                "result": "warn",
                "detail": "Detected wide column spacing that may indicate multi-column tables.",
            }
        )
    else:
        findings.append(
            {
                "check": "Tables, columns, text boxes",
                "result": "pass",
                "detail": "Clean single-column ATS text flow detected.",
            }
        )

    # 3 & 4. PDF image/font checks when PDF file is available
    has_image_only = False
    unusual_fonts: list[str] = []
    page_count = 1
    if pdf_path and os.path.exists(pdf_path):
        try:
            doc = fitz.open(pdf_path)
            page_count = len(doc)
            total_images = 0
            for page in doc:
                total_images += len(page.get_images())
                for font_tuple in page.get_fonts():
                    fname = (font_tuple[3] or "").lower()
                    if fname and not any(std in fname for std in STANDARD_PDF_FONTS):
                        unusual_fonts.append(font_tuple[3])
            doc.close()
            if total_images > 0 and len(text) < 100:
                has_image_only = True
        except Exception:
            pass

    if has_image_only:
        score -= 25
        findings.append(
            {
                "check": "Text embedded in images",
                "result": "fail",
                "detail": "PDF contains images with minimal extractable text.",
            }
        )
    else:
        findings.append(
            {
                "check": "Text embedded in images",
                "result": "pass",
                "detail": "Text is 100% selectable and machine-readable.",
            }
        )

    if unusual_fonts:
        score -= 5
        findings.append(
            {
                "check": "Unusual or decorative fonts",
                "result": "warn",
                "detail": f"Non-standard fonts detected: {', '.join(sorted(set(unusual_fonts))[:3])}.",
            }
        )
    else:
        findings.append(
            {
                "check": "Unusual or decorative fonts",
                "result": "pass",
                "detail": "Standard ATS-safe typography used.",
            }
        )

    # 5. Contact details & links
    has_email = bool(re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text))
    has_phone_or_link = bool(
        re.search(r"(?:\+?\d[\d\s\-()]{7,}\d|github\.com|linkedin\.com|http)", text, re.I)
    )
    if has_email and has_phone_or_link:
        findings.append(
            {
                "check": "Contact details and links",
                "result": "pass",
                "detail": "Email address and phone/profile links verified.",
            }
        )
    else:
        score -= 15
        findings.append(
            {
                "check": "Contact details and links",
                "result": "fail",
                "detail": "Include both an email address and phone/LinkedIn/GitHub link.",
            }
        )

    # 6. Action verbs & bullet structure in Projects / Experience
    proj_exp_text = f"{sections.get('projects', '')}\n{sections.get('experience', '')}".strip()
    if proj_exp_text:
        has_action = any(
            re.search(rf"\b{re.escape(v)}\b", proj_exp_text, re.I) for v in ACTION_VERBS
        )
        if has_action:
            findings.append(
                {
                    "check": "Action-oriented project/experience bullets",
                    "result": "pass",
                    "detail": "Strong technical action verbs found in projects/experience.",
                }
            )
        else:
            score -= 5
            findings.append(
                {
                    "check": "Action-oriented project/experience bullets",
                    "result": "warn",
                    "detail": "Start project and internship bullet points with action verbs (e.g. Built, Developed, Engineered).",
                }
            )

    # 7. Date consistency
    slash_dates = len(re.findall(r"\b\d{2}/\d{4}\b", text))
    word_dates = len(
        re.findall(
            r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4}\b",
            text,
            re.I,
        )
    )
    if slash_dates > 0 and word_dates > 0:
        score -= 5
        findings.append(
            {
                "check": "Date formats consistent",
                "result": "warn",
                "detail": "Mixed date formats detected (e.g. MM/YYYY and Month YYYY).",
            }
        )
    else:
        findings.append(
            {
                "check": "Date formats consistent",
                "result": "pass",
                "detail": "Date formatting is consistent across sections.",
            }
        )

    # 8. Reasonable length
    if page_count > 2 or len(text.split()) > 1200:
        score -= 5
        findings.append(
            {
                "check": "Reasonable length (1-2 pages)",
                "result": "info",
                "detail": "Consider keeping your resume concise (1 to 2 pages).",
            }
        )
    else:
        findings.append(
            {
                "check": "Reasonable length (1-2 pages)",
                "result": "pass",
                "detail": "Length is optimal (within 1-2 pages).",
            }
        )

    return {
        "label": "ATS-friendliness guidance",
        "score": max(0, min(100, score)),
        "findings": findings,
    }
