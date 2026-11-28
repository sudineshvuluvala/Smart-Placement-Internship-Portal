import logging
import smtplib
from email.message import EmailMessage
from email.utils import formataddr
from flask import current_app

logger = logging.getLogger(__name__)


def send_email(
    to_email: str,
    subject: str,
    body_text: str,
    reply_to: str | None = None,
    sender_name: str | None = None,
    sender_email: str | None = None,
) -> bool:
    """Send an email via Gmail/SMTP with optional sender/Reply-To identity, or log in test mode."""
    smtp_from = current_app.config.get("MAIL_FROM") or current_app.config.get("SMTP_USER") or "no-reply@example.edu"
    effective_reply_to = reply_to or sender_email
    display_name = (
        f"{sender_name} <{sender_email}>"
        if (sender_name and sender_email)
        else (sender_name or sender_email or current_app.config.get("COLLEGE_NAME", "Placement Portal"))
    )

    if current_app.config.get("MAIL_SUPPRESS_SEND", False):
        logger.info(
            "Email suppressed (dev/test) -> from=%s reply_to=%s to=%s subject=%s",
            display_name,
            effective_reply_to,
            to_email,
            subject,
        )
        if not current_app.config.get("TESTING", False):
            print(
                f"\n--- [DEV EMAIL] From: {display_name} | Reply-To: {effective_reply_to or smtp_from} | "
                f"To: {to_email} | Subject: {subject} ---\n{body_text}\n---\n"
            )
        return True

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((display_name, smtp_from))
    msg["To"] = to_email
    if effective_reply_to:
        msg["Reply-To"] = formataddr((sender_name or effective_reply_to, effective_reply_to))
    msg.set_content(body_text)

    host = current_app.config.get("SMTP_HOST", "smtp.gmail.com")
    port = int(current_app.config.get("SMTP_PORT", 587))
    user = (current_app.config.get("SMTP_USER") or smtp_from).strip()
    raw_password = (current_app.config.get("SMTP_PASSWORD") or "").strip()
    # Gmail App Passwords are displayed as 4 groups of 4 chars with spaces; normalize both forms
    clean_password = raw_password.replace(" ", "")

    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=15) as server:
                if user and clean_password:
                    server.login(user, clean_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=15) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                if user and clean_password:
                    server.login(user, clean_password)
                server.send_message(msg)
        logger.info("Sent email via SMTP -> to=%s subject=%s (reply_to=%s)", to_email, subject, effective_reply_to)
        return True
    except Exception as exc:
        logger.error("Failed to send email to %s: %s", to_email, exc)
        if not current_app.config.get("TESTING", False):
            print(
                f"\n--- [SMTP FALLBACK LOG ({exc})] From: {display_name} | "
                f"Reply-To: {effective_reply_to or smtp_from} | To: {to_email} | Subject: {subject} ---\n"
                f"{body_text}\n---\n"
            )
        return False


def send_verification_email(name: str, to_email: str, verify_url: str) -> bool:
    """Send account email verification link."""
    college = current_app.config.get("COLLEGE_NAME", "Placement Portal")
    subject = f"[{college}] Verify your email address"
    body = (
        f"Hello {name},\n\n"
        f"Please verify your email address for {college} by visiting:\n"
        f"{verify_url}\n\n"
        "This link is single-use and expires in 24 hours.\n"
    )
    return send_email(to_email, subject, body)


def send_password_reset_email(name: str, to_email: str, reset_url: str) -> bool:
    """Send single-use password reset link from main system email."""
    college = current_app.config.get("COLLEGE_NAME", "Placement Portal")
    main_mail = current_app.config.get("MAIL_FROM") or current_app.config.get("SMTP_USER") or "no-reply@example.edu"
    subject = f"[{college}] Password Reset Request"
    body = (
        f"Hello {name},\n\n"
        f"A password reset was requested for your {college} account ({to_email}).\n"
        f"Sent from Main Portal Mail: {main_mail}\n\n"
        f"Reset your password using this single-use link (expires in 30 minutes):\n"
        f"{reset_url}\n\n"
        "If you did not request this, you can safely ignore this email.\n"
    )
    return send_email(
        to_email,
        subject,
        body,
        reply_to=main_mail,
        sender_name=f"{college} ({main_mail})",
        sender_email=main_mail,
    )


def dispatch_deadline_reminders() -> int:
    """Queue 3-day and 1-day deadline reminders for open jobs (deduplicated)."""
    from datetime import timedelta, timezone
    from app.extensions import db
    from app.models.base import utcnow
    from app.models.identity import User
    from app.models.jobs import InternshipJob
    from app.models.system import Notification

    now = utcnow()
    open_jobs = InternshipJob.query.filter(
        InternshipJob.status == "open", InternshipJob.deadline.isnot(None)
    ).all()
    students = User.query.filter_by(role="student", is_active=True).all()
    sent_count = 0

    for job in open_jobs:
        dl = job.deadline
        if dl.tzinfo is None:
            dl = dl.replace(tzinfo=timezone.utc)
        delta = dl - now
        if timedelta(0) < delta <= timedelta(days=1):
            reminder_type = f"deadline_1d_job_{job.job_id}"
            label = "1 day"
        elif timedelta(days=1) < delta <= timedelta(days=3):
            reminder_type = f"deadline_3d_job_{job.job_id}"
            label = "3 days"
        else:
            continue

        for student in students:
            exists = Notification.query.filter_by(
                user_id=student.user_id, type=reminder_type
            ).first()
            if exists:
                continue
            msg = f"Reminder: '{job.title}' ({job.company.company_name}) deadline is within {label}."
            db.session.add(
                Notification(
                    user_id=student.user_id,
                    type=reminder_type,
                    message=msg,
                    channel="in_app",
                    sent_at=now,
                )
            )
            send_email(student.email, "Placement Deadline Reminder", msg)
            sent_count += 1

    db.session.commit()
    return sent_count
