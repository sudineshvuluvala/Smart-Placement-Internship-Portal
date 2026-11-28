import io
import os
import fitz
from app.models.resumes import Resume
from tests.conftest import extract_csrf, login_as


def _make_pdf_bytes(text: str | None) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    if text:
        page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_upload_valid_pdf_and_detect_sections(app, client, student_user):
    login_as(client, "alice@example.edu", "StrongPass123!")
    resp = client.get("/resumes/upload")
    csrf = extract_csrf(resp.data)

    pdf_bytes = _make_pdf_bytes(
        "Education\nB.Tech Computer Science, 2027\n"
        "Skills\nPython, Flask, MySQL, Git\n"
        "Projects\nSmart Placement Portal using Flask and MySQL."
    )
    upload = client.post(
        "/resumes/upload",
        data={
            "csrf_token": csrf,
            "title": "Backend Intern Resume",
            "file": (io.BytesIO(pdf_bytes), "resume.pdf", "application/pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert upload.status_code == 200
    resume = Resume.query.filter_by(user_id=student_user.user_id).first()
    assert resume is not None
    assert "education" in resume.content_json
    assert "skills" in resume.content_json
    assert "projects" in resume.content_json

    # File stored outside web root with randomized name
    stored_path = os.path.join(app.config["UPLOAD_FOLDER"], resume.file_path)
    assert os.path.exists(stored_path)

    # Delete resume removes file and DB record
    del_csrf = extract_csrf(upload.data)
    del_resp = client.post(
        f"/resumes/{resume.resume_id}/delete",
        data={"csrf_token": del_csrf},
        follow_redirects=True,
    )
    assert del_resp.status_code == 200
    assert Resume.query.count() == 0
    assert not os.path.exists(stored_path)


def test_reject_exe_renamed_as_pdf(client, student_user):
    login_as(client, "alice@example.edu", "StrongPass123!")
    csrf = extract_csrf(client.get("/resumes/upload").data)

    fake_pdf = client.post(
        "/resumes/upload",
        data={
            "csrf_token": csrf,
            "title": "Malicious",
            "file": (io.BytesIO(b"MZ\x90\x00fake-executable"), "malware.pdf", "application/pdf"),
        },
        content_type="multipart/form-data",
    )
    assert fake_pdf.status_code == 400
    assert Resume.query.count() == 0


def test_reject_scanned_empty_pdf(client, student_user):
    login_as(client, "alice@example.edu", "StrongPass123!")
    csrf = extract_csrf(client.get("/resumes/upload").data)

    empty_pdf_bytes = _make_pdf_bytes(None)
    resp = client.post(
        "/resumes/upload",
        data={
            "csrf_token": csrf,
            "title": "Scanned",
            "file": (io.BytesIO(empty_pdf_bytes), "scanned.pdf", "application/pdf"),
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert b"OCR is not supported" in resp.data


def test_resume_ownership_isolation(app, client, student_user):
    from app.extensions import db
    from app.models.identity import User

    other = User(name="Other", email="other@example.edu", role="student", email_verified=True)
    other.set_password("OtherPass123!")
    db.session.add(other)
    db.session.flush()
    other_resume = Resume(
        user_id=other.user_id, title="Other Resume", source="uploaded", parsed_text="Some text"
    )
    db.session.add(other_resume)
    db.session.commit()

    login_as(client, "alice@example.edu", "StrongPass123!")
    assert client.get(f"/resumes/{other_resume.resume_id}").status_code == 404


def test_detect_sections_unwraps_broken_pdf_lines_and_strips_duplicate_header():
    from app.services.ats_checker import run_ats_check
    from app.services.resume_parser import detect_sections

    raw_pdf_text = (
        "SUDINESH REDDY VULUVALA\n"
        "Entry-Level Cybersecurity Analyst | Python Developer\n"
        "Nandyal, Andhra Pradesh, India | +91 76610 20602 | sudineshreddy@gmail.com | GitHub | LinkedIn\n"
        "PROFESSIONAL SUMMARY\n"
        "B.Tech Computer Science and Engineering graduate (2026) with five cybersecurity and development\n"
        "internships, a machine\n"
        "learning-based Android malware detection project, and multiple industry-recognised certifications.\n"
        "TECHNICAL SKILLS & TOOLS\n"
        "Cybersecurity: Ethical Hacking, Penetration Testing, Vulnerability Assessment Languages: Python, Java, C, SQL\n"
        "PROJECTS & PORTFOLIO WORK\n"
        "Automated Android Malware Detection Using Optimal Ensemble Learning\n"
        "• Built a Django web app that classifies Android apps as malware or benign using an ensemble of LS-SVM, Kernel Extreme\n"
        "Learning Machine and Regularized Random Vector Functional Link Network.\n"
        "EDUCATION\n"
        "B.Tech Computer Science and Engineering (2022 - 2026) | CGPA: 7.50\n"
    )
    secs = detect_sections(raw_pdf_text)
    assert "SUDINESH REDDY VULUVALA" not in secs.get("summary", "")
    assert "other" not in secs
    assert "\n" not in secs["summary"]
    assert "Languages: Python" in secs["skills"]
    assert "\nLearning Machine" not in secs["projects"]

    ats = run_ats_check(raw_pdf_text)
    assert ats["score"] >= 95
    assert all(f["result"] == "pass" for f in ats["findings"])
