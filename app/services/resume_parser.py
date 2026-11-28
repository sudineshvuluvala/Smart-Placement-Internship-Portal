import re
from typing import Any
import fitz  # PyMuPDF


class PDFValidationError(ValueError):
    """Raised when an uploaded file fails extension, MIME, size, or magic-byte checks."""


class ScannedOrEmptyPDFError(ValueError):
    """Raised when a PDF contains no extractable text (e.g. scanned image PDF)."""


SECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "summary",
        re.compile(
            r"^(?:career\s+|professional\s+)?(?:summary|objective|profile|about\s+me)\s*:?$",
            re.I,
        ),
    ),
    (
        "education",
        re.compile(
            r"^(?:education|academic\s+background|academic\s+qualifications|qualifications)\s*:?$",
            re.I,
        ),
    ),
    (
        "skills",
        re.compile(
            r"^(?:technical\s+)?(?:skills(?:\s*&\s*tools)?|core\s+competencies|technologies|tech\s+stack)\s*:?$",
            re.I,
        ),
    ),
    (
        "projects",
        re.compile(
            r"^(?:academic\s+|personal\s+|featured\s+|key\s+)?projects?(?:\s*&\s*(?:portfolio(?:\s+work)?|work))?\s*:?$",
            re.I,
        ),
    ),
    (
        "experience",
        re.compile(
            r"^(?:work\s+|internship\s+|professional\s+)?(?:experience|internships?|work\s*&\s*internship\s+experience|employment)\s*:?$",
            re.I,
        ),
    ),
    (
        "certificates",
        re.compile(
            r"^(?:certifications?(?:\s*&\s*achievements?)?|certificates?|achievements?|awards?)\s*:?$",
            re.I,
        ),
    ),
]


def validate_pdf_upload(file_storage: Any, max_mb: int = 5) -> bytes:
    """Validate uploaded PDF by extension, MIME type, size, and %PDF- magic header."""
    if not file_storage or not getattr(file_storage, "filename", ""):
        raise PDFValidationError("No file selected.")

    filename = file_storage.filename.strip()
    if not filename.lower().endswith(".pdf"):
        raise PDFValidationError("Only .pdf files are allowed.")

    allowed_mimes = {"application/pdf", "application/x-pdf", "application/octet-stream"}
    if file_storage.mimetype and file_storage.mimetype.lower() not in allowed_mimes:
        raise PDFValidationError("Invalid MIME type; expected application/pdf.")

    data = file_storage.read()
    if not data:
        raise PDFValidationError("Uploaded file is empty.")

    max_bytes = max_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise PDFValidationError(f"File exceeds maximum allowed size of {max_mb} MB.")

    if not data.startswith(b"%PDF-"):
        raise PDFValidationError("File content is not a valid PDF document.")

    file_storage.seek(0)
    return data


def _unwrap_section_lines(lines: list[str], section_name: str) -> str:
    """Join hard-wrapped PDF lines inside a section into clean, unbroken bullets or paragraphs."""
    if not lines:
        return ""

    if section_name == "skills":
        raw_joined = "\n".join(lines)
        # Split inline category labels like "Languages: Python, Java ML & Web: scikit-learn"
        raw_joined = re.sub(
            r"\s+(?=[A-Z][A-Za-z0-9/&+\-\s]{1,24}:\s)",
            "\n",
            raw_joined,
        )
        skill_lines: list[str] = []
        for ln in raw_joined.splitlines():
            clean = ln.strip()
            if not clean:
                continue
            if (
                skill_lines
                and ":" not in clean
                and not clean.startswith(("•", "-", "*"))
                and skill_lines[-1].endswith(",")
            ):
                skill_lines[-1] = f"{skill_lines[-1]} {clean}"
            else:
                skill_lines.append(clean)
        return "\n".join(skill_lines)

    out: list[str] = []
    for raw in lines:
        line = re.sub(r"\s+", " ", raw).strip()
        if not line:
            continue
        is_bullet = bool(re.match(r"^[•\-*▪◦]\s*", line))
        if is_bullet:
            cleaned_bullet = re.sub(r"^[•\-*▪◦]\s*", "", line)
            out.append(f"• {cleaned_bullet}")
            continue

        if not out:
            out.append(line)
            continue

        prev = out[-1]
        prev_is_bullet = prev.startswith("• ")
        # Check if this line is a hard-wrapped continuation of the previous bullet or paragraph
        starts_lowercase = bool(re.match(r"^[a-z0-9(]", line))
        prev_incomplete = not prev.endswith((".", "!", "?", ":")) and (
            prev.endswith((",", ";", "-", "and", "or", "with", "using", "for", "to", "in", "on", "of", "by", "as", "a", "an", "the"))
            or len(prev) >= 58
            or starts_lowercase
        )

        if section_name == "summary":
            out[-1] = f"{prev} {line}"
        elif prev_is_bullet and (starts_lowercase or prev_incomplete):
            out[-1] = f"{prev} {line}"
        elif not prev_is_bullet and starts_lowercase and prev_incomplete:
            out[-1] = f"{prev} {line}"
        else:
            out.append(line)

    return "\n".join(out)


def detect_sections(text: str) -> dict[str, str]:
    """Split extracted resume text into standard sections and clean up PDF line-wrap artifacts."""
    sections: dict[str, list[str]] = {
        "summary": [],
        "education": [],
        "skills": [],
        "projects": [],
        "experience": [],
        "certificates": [],
        "other": [],
    }
    current = "other"

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        matched_section = None
        inline_remainder = ""
        for sec_name, pattern in SECTION_PATTERNS:
            if pattern.match(line):
                matched_section = sec_name
                break
        if not matched_section:
            # Handle inline headings like "Skills: Python, Flask" or "Education: B.Tech CSE 2026"
            inline_match = re.match(
                r"^(?P<head>(?:professional\s+|career\s+)?(?:summary|objective|profile)|"
                r"education|academic\s+qualifications|"
                r"(?:technical\s+)?skills(?:\s*&\s*tools)?|"
                r"(?:featured\s+|academic\s+|personal\s+)?projects?(?:\s*&\s*portfolio(?:\s+work)?)?|"
                r"(?:work\s+|internship\s+)?(?:experience|internships?)|"
                r"certifications?(?:\s*&\s*achievements?)?|certificates?)\s*:\s*(?P<rest>.+)$",
                line,
                re.I,
            )
            if inline_match:
                h_low = inline_match.group("head").lower()
                inline_remainder = inline_match.group("rest").strip()
                if "skill" in h_low:
                    matched_section = "skills"
                elif "educat" in h_low or "qualif" in h_low:
                    matched_section = "education"
                elif "project" in h_low:
                    matched_section = "projects"
                elif "experien" in h_low or "intern" in h_low:
                    matched_section = "experience"
                elif "certif" in h_low:
                    matched_section = "certificates"
                else:
                    matched_section = "summary"

        if matched_section:
            current = matched_section
            if inline_remainder:
                sections[current].append(inline_remainder)
            continue
        sections[current].append(line)

    # Filter out top contact-header lines from 'other' so another person's name/contact isn't dumped into Summary
    if sections["other"]:
        cleaned_other: list[str] = []
        for idx, ln in enumerate(sections["other"]):
            has_email_or_phone = bool(
                re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", ln)
                or re.search(r"(?:\+?\d[\d\s\-()]{7,}\d|github\.com|linkedin\.com)", ln, re.I)
            )
            is_short_header = idx <= 2 and len(ln) < 75 and not ln.endswith(".")
            if has_email_or_phone or is_short_header:
                continue
            cleaned_other.append(ln)
        sections["other"] = cleaned_other

    result: dict[str, str] = {}
    for k, v in sections.items():
        if not v:
            continue
        result[k] = _unwrap_section_lines(v, k)
    return result


def extract_pdf_text_and_sections(pdf_path: str) -> tuple[str, dict[str, str], int]:
    """Extract text from a PDF file and detect resume sections.

    Returns (full_text, sections_dict, page_count).
    """
    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        raise PDFValidationError("Unable to open PDF file; it may be corrupted.") from exc

    pages_text: list[str] = []
    page_count = len(doc)
    try:
        for page in doc:
            pages_text.append(page.get_text("text") or "")
    finally:
        doc.close()

    full_text = "\n".join(pages_text).strip()
    non_ws_count = len(re.sub(r"\s+", "", full_text))
    if non_ws_count < 30:
        raise ScannedOrEmptyPDFError(
            "This PDF appears to be empty or scanned. OCR is not supported in the MVP; "
            "please upload a text-based PDF."
        )

    sections = detect_sections(full_text)
    return full_text, sections, page_count
