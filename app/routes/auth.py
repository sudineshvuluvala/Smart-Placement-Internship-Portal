from datetime import datetime, timedelta, timezone
from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from app.extensions import db, limiter
from app.models.base import utcnow
from app.models.identity import (
    EmailVerificationToken,
    PasswordResetToken,
    RecruiterProfile,
    StudentProfile,
    User,
)
from app.models.jobs import Company
from app.services.notifier import send_password_reset_email, send_verification_email
from app.services.security import (
    generate_math_captcha,
    generate_raw_token,
    hash_token,
    verify_math_captcha,
)

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


def _as_utc(dt: datetime) -> datetime:
    """Normalize naive datetimes (e.g. from SQLite) to UTC-aware."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


@auth_bp.route("/register", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def register():
    """Register a new student or recruiter account with CAPTCHA and email verification."""
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        role = (request.form.get("role") or "student").strip().lower()
        captcha_answer = request.form.get("captcha_answer") or ""

        if role not in ("student", "recruiter", "admin"):
            role = "student"

        if not verify_math_captcha(captcha_answer):
            flash("Invalid CAPTCHA answer. Please try again.", "danger")
            return render_template("auth/register.html", captcha_question=generate_math_captcha()), 400

        if not name or not email or len(password) < 8:
            flash("Name, valid email, and password (min 8 characters) are required.", "danger")
            return render_template("auth/register.html", captcha_question=generate_math_captcha()), 400

        if User.query.filter_by(email=email).first():
            flash("An account with this email already exists.", "warning")
            return render_template("auth/register.html", captcha_question=generate_math_captcha()), 409

        auto_verify_dev = not current_app.config.get("TESTING", False)
        user = User(
            name=name,
            email=email,
            role=role,
            email_verified=auto_verify_dev,
            is_active=True,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.flush()

        if role == "student":
            db.session.add(
                StudentProfile(
                    user_id=user.user_id,
                    college=current_app.config.get("COLLEGE_NAME"),
                )
            )
        elif role == "recruiter":
            company_name = (request.form.get("company_name") or "").strip()[:200]
            website = (request.form.get("website") or "").strip()[:255] or None
            designation = (request.form.get("designation") or "").strip()[:120] or "Recruiter"
            company_id = None
            if company_name:
                company = Company.query.filter_by(company_name=company_name).first()
                if not company:
                    company = Company(company_name=company_name, website=website)
                    db.session.add(company)
                    db.session.flush()
                company_id = company.company_id
            db.session.add(
                RecruiterProfile(
                    user_id=user.user_id,
                    company_id=company_id,
                    designation=designation,
                )
            )

        raw_token = generate_raw_token()
        expiry = utcnow() + timedelta(
            minutes=current_app.config.get("EMAIL_VERIFY_EXPIRY_MINUTES", 1440)
        )
        db.session.add(
            EmailVerificationToken(
                user_id=user.user_id,
                token_hash=hash_token(raw_token),
                expires_at=expiry,
            )
        )
        db.session.commit()

        verify_url = url_for("auth.verify_email", token=raw_token, _external=True)
        send_verification_email(user.name, user.email, verify_url)

        if auto_verify_dev:
            flash("Registration successful! Your account is ready to log in.", "success")
        else:
            flash("Registration successful! Please check your email to verify your account.", "success")
        return redirect(url_for("auth.login", role=role))

    return render_template("auth/register.html", captcha_question=generate_math_captcha())


@auth_bp.route("/register/recruiter", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def register_recruiter():
    """Dedicated registration page for company recruiters."""
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        company_name = (request.form.get("company_name") or "").strip()[:200]
        website = (request.form.get("website") or "").strip()[:255] or None
        designation = (request.form.get("designation") or "").strip()[:120] or "Recruiter"
        captcha_answer = request.form.get("captcha_answer") or ""

        if not verify_math_captcha(captcha_answer):
            flash("Invalid CAPTCHA answer. Please try again.", "danger")
            return render_template("auth/register_recruiter.html", captcha_question=generate_math_captcha()), 400

        if not name or not email or not company_name or len(password) < 8:
            flash("Full name, work email, company name, and password (min 8 characters) are required.", "danger")
            return render_template("auth/register_recruiter.html", captcha_question=generate_math_captcha()), 400

        if User.query.filter_by(email=email).first():
            flash("An account with this email already exists.", "warning")
            return render_template("auth/register_recruiter.html", captcha_question=generate_math_captcha()), 409

        company = Company.query.filter_by(company_name=company_name).first()
        if not company:
            company = Company(company_name=company_name, website=website)
            db.session.add(company)
            db.session.flush()

        auto_verify_dev = not current_app.config.get("TESTING", False)
        user = User(
            name=name,
            email=email,
            role="recruiter",
            email_verified=auto_verify_dev,
            is_active=True,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.flush()

        db.session.add(
            RecruiterProfile(
                user_id=user.user_id,
                company_id=company.company_id,
                designation=designation,
            )
        )

        raw_token = generate_raw_token()
        expiry = utcnow() + timedelta(
            minutes=current_app.config.get("EMAIL_VERIFY_EXPIRY_MINUTES", 1440)
        )
        db.session.add(
            EmailVerificationToken(
                user_id=user.user_id,
                token_hash=hash_token(raw_token),
                expires_at=expiry,
            )
        )
        db.session.commit()

        verify_url = url_for("auth.verify_email", token=raw_token, _external=True)
        send_verification_email(user.name, user.email, verify_url)

        if auto_verify_dev:
            flash(f"Recruiter account created for {company.company_name}! You may now log in.", "success")
        else:
            flash("Recruiter registration successful! Please verify your email.", "success")
        return redirect(url_for("auth.login", role="recruiter"))

    return render_template("auth/register_recruiter.html", captcha_question=generate_math_captcha())


@auth_bp.route("/verify/<token>", methods=["GET"])
def verify_email(token: str):
    """Verify a user's email using a single-use expiring token."""
    token_record = EmailVerificationToken.query.filter_by(token_hash=hash_token(token)).first()
    if not token_record or token_record.used_at is not None:
        flash("Verification link is invalid or has already been used.", "danger")
        return redirect(url_for("auth.login")), 400

    if _as_utc(token_record.expires_at) < utcnow():
        flash("Verification link has expired. Please request a new one.", "danger")
        return redirect(url_for("auth.login")), 400

    user = db.session.get(User, token_record.user_id)
    if not user:
        flash("Account not found.", "danger")
        return redirect(url_for("auth.login")), 404

    user.email_verified = True
    token_record.used_at = utcnow()
    db.session.commit()

    flash("Email verified! You may now log in.", "success")
    return redirect(url_for("auth.login"))


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def login():
    """Authenticate user with rate limiting, role portal selection, and email verification check."""
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    selected_role = (request.args.get("role") or request.form.get("login_role") or "").strip().lower()
    if selected_role not in ("student", "recruiter", "admin"):
        selected_role = ""

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        user = User.query.filter_by(email=email).first()

        if not user or not user.check_password(password):
            flash("Invalid email or password.", "danger")
            return render_template("auth/login.html", selected_role=selected_role), 401

        if selected_role and user.role != selected_role:
            flash(
                f"This account is registered as '{user.role}'. Please use the {user.role.title()} Login tab.",
                "warning",
            )
            return render_template("auth/login.html", selected_role=user.role), 403

        if not user.is_active:
            flash("Your account has been deactivated. Contact the placement cell.", "danger")
            return render_template("auth/login.html", selected_role=selected_role), 403

        if not user.email_verified:
            flash("Please verify your email address before logging in.", "warning")
            return render_template("auth/login.html", selected_role=selected_role), 403

        user.last_login = utcnow()
        db.session.commit()
        login_user(user)
        flash("Welcome back!", "success")
        return redirect(url_for("main.dashboard"))

    return render_template("auth/login.html", selected_role=selected_role or "student")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    """Log out the current user."""
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("main.index"))


@auth_bp.route("/forgot", methods=["GET", "POST"])
@limiter.limit("5 per minute")
def forgot_password():
    """Issue a single-use expiring password reset token."""
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        user = User.query.filter_by(email=email).first()
        if user and user.is_active:
            raw_token = generate_raw_token()
            expiry = utcnow() + timedelta(
                minutes=current_app.config.get("PASSWORD_RESET_EXPIRY_MINUTES", 30)
            )
            db.session.add(
                PasswordResetToken(
                    user_id=user.user_id,
                    token_hash=hash_token(raw_token),
                    expires_at=expiry,
                )
            )
            db.session.commit()
            reset_url = url_for("auth.reset_password", token=raw_token, _external=True)
            sent = send_password_reset_email(user.name, user.email, reset_url)
            if not sent:
                from app.models.system import AuditLog

                db.session.add(
                    AuditLog(
                        actor_id=user.user_id,
                        action="email_delivery_failed",
                        entity="users",
                        entity_id=user.user_id,
                        details="Password reset email could not be delivered (check SMTP_USER / SMTP_PASSWORD in .env).",
                    )
                )
                db.session.commit()

        flash(
            "If an account with that email exists, a password reset link has been sent.",
            "info",
        )
        return redirect(url_for("auth.login"))

    return render_template("auth/forgot.html")


@auth_bp.route("/reset/<token>", methods=["GET", "POST"])
def reset_password(token: str):
    """Reset password using a single-use expiring token."""
    token_record = PasswordResetToken.query.filter_by(token_hash=hash_token(token)).first()
    if not token_record or token_record.used_at is not None:
        flash("Password reset link is invalid or has already been used.", "danger")
        return redirect(url_for("auth.login")), 400

    if _as_utc(token_record.expires_at) < utcnow():
        flash("Password reset link has expired.", "danger")
        return redirect(url_for("auth.forgot_password")), 400

    if request.method == "POST":
        new_password = request.form.get("password") or ""
        if len(new_password) < 8:
            flash("Password must be at least 8 characters long.", "danger")
            return render_template("auth/reset.html", token=token), 400

        user = db.session.get(User, token_record.user_id)
        if not user:
            flash("Account not found.", "danger")
            return redirect(url_for("auth.login")), 404

        user.set_password(new_password)
        token_record.used_at = utcnow()
        db.session.commit()

        flash("Your password has been updated. Please log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/reset.html", token=token)
