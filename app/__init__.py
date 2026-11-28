import os
import click
from flask import Flask
from config import config_by_name
from app.extensions import csrf, db, limiter, login_manager, migrate


def create_app(config_name: str | None = None) -> Flask:
    """Application factory for the Smart Placement & Internship Portal."""
    if config_name is None:
        config_name = os.environ.get("FLASK_ENV", "development")

    app = Flask(__name__, instance_relative_config=False)
    app.config.from_object(config_by_name.get(config_name, config_by_name["development"]))

    # Ensure protected directories outside web root exist
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(app.config["GENERATED_RESUMES_FOLDER"], exist_ok=True)

    # Initialize extensions
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)

    # Import models so Alembic sees all tables
    from app import models  # noqa: F401
    from app.models.identity import User

    @login_manager.user_loader
    def load_user(user_id: str):
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    # Register blueprints
    from app.routes.main import main_bp
    from app.routes.auth import auth_bp
    from app.routes.student import student_bp
    from app.routes.admin import admin_bp
    from app.routes.recruiter import recruiter_bp
    from app.routes.resume import resume_bp
    from app.routes.analysis import analysis_bp
    from app.routes.skill_gap import skill_gap_bp
    from app.routes.settings import settings_bp
    from app.routes.jobs import jobs_bp
    from app.routes.interview import interview_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(recruiter_bp)
    app.register_blueprint(resume_bp)
    app.register_blueprint(analysis_bp)
    app.register_blueprint(skill_gap_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(jobs_bp)
    app.register_blueprint(interview_bp)

    @app.after_request
    def apply_security_headers(response):
        """Attach baseline security headers including CSP."""
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
            "img-src 'self' data:; "
            "font-src 'self' https://cdn.jsdelivr.net https://fonts.gstatic.com; "
            "frame-ancestors 'none';",
        )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response

    @app.context_processor
    def inject_branding():
        return {
            "college_name": app.config["COLLEGE_NAME"],
            "grievance_email": app.config["GRIEVANCE_EMAIL"],
            "policy_version": app.config["PRIVACY_POLICY_VERSION"],
            "retention_months": app.config["RETENTION_MONTHS"],
        }

    @app.template_filter("format_jd")
    def format_jd_filter(raw_text: str) -> str:
        """Format raw or inline-pasted Job Descriptions into clean structured HTML."""
        import re
        from markupsafe import Markup, escape

        if not raw_text:
            return Markup('<span class="text-muted">No detailed description provided.</span>')

        text = str(raw_text).strip()
        # Insert line breaks before common inline JD section headers
        section_headers = (
            "Job Description",
            "Role:",
            "Company:",
            "Openings:",
            "Location:",
            "Duration:",
            "Stipend:",
            "Bond:",
            "Certificate Submission:",
            "Requirements",
            "Responsibilities",
            "Qualifications",
            "Eligibility Criteria",
            "Education:",
            "Graduation years:",
            "Experience level:",
            "Note",
            "Job Location",
            "Secondary Skills",
            "About Company",
            "Job Details",
            "Work mode",
            "Interview mode",
        )
        for hdr in section_headers:
            text = re.sub(rf"(?<!^)(?<!\n)\s+({re.escape(hdr)})", r"\n\1", text)

        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        out_lines: list[str] = []
        for ln in lines:
            safe_ln = str(escape(ln))
            for hdr in section_headers:
                esc_hdr = str(escape(hdr))
                if safe_ln.startswith(esc_hdr):
                    rest = safe_ln[len(esc_hdr):].lstrip(" :")
                    if rest:
                        safe_ln = f"<strong>{esc_hdr.rstrip(':')}:</strong> {rest}"
                    else:
                        safe_ln = f"<div class='fw-bold text-primary mt-2'>{esc_hdr}</div>"
                    break
            if safe_ln.startswith("<div"):
                out_lines.append(safe_ln)
            else:
                out_lines.append(f"<div class='mb-1'>{safe_ln}</div>")
        return Markup("".join(out_lines))

    @app.cli.command("seed-admin")
    @click.option("--email", required=True, help="Admin email address")
    @click.option("--name", default="Placement Admin", help="Admin display name")
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
    def seed_admin(email: str, name: str, password: str):
        """Create an initial placement administrator account."""
        existing = User.query.filter_by(email=email.strip().lower()).first()
        if existing:
            click.echo("A user with this email already exists.")
            return
        admin_user = User(
            name=name.strip(),
            email=email.strip().lower(),
            role="admin",
            email_verified=True,
            is_active=True,
        )
        admin_user.set_password(password)
        db.session.add(admin_user)
        db.session.commit()
        click.echo(f"Created admin user: {admin_user.email}")

    @app.cli.command("seed-skills")
    def seed_skills_cmd():
        """Seed default skills_master, skill_synonyms, and learning_resources entries."""
        from app.services.jd_matcher import seed_default_skills
        from app.services.skill_gap import seed_default_learning_resources

        seed_default_skills()
        seed_default_learning_resources()
        click.echo("Default skills, synonyms, and learning resources seeded.")

    @app.cli.command("init-db")
    def init_db_cmd():
        """Create the configured MySQL database if it does not already exist."""
        import pymysql
        from sqlalchemy.engine.url import make_url

        url = make_url(app.config["SQLALCHEMY_DATABASE_URI"])
        if not url.drivername.startswith("mysql"):
            click.echo(f"Skipping CREATE DATABASE for non-MySQL URI ({url.drivername}).")
            return
        db_name = url.database
        conn = pymysql.connect(
            host=url.host or "localhost",
            port=url.port or 3306,
            user=url.username,
            password=url.password or "",
        )
        try:
            with conn.cursor() as cur:
                cur.execute(
                    f"CREATE DATABASE IF NOT EXISTS `{db_name}` "
                    "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
                )
            conn.commit()
            click.echo(f"Database '{db_name}' is ready.")
        finally:
            conn.close()

    @app.cli.command("verify-user")
    @click.option("--email", required=True, help="Email address of the user to verify")
    def verify_user_cmd(email: str):
        """Mark a user's email as verified (useful in local dev without SMTP)."""
        user = User.query.filter_by(email=email.strip().lower()).first()
        if not user:
            click.echo("User not found.")
            return
        user.email_verified = True
        db.session.commit()
        click.echo(f"Verified user: {user.email}")

    @app.cli.command("send-reminders")
    def send_reminders_cmd():
        """Dispatch 3-day and 1-day job deadline reminders."""
        from app.services.notifier import dispatch_deadline_reminders

        count = dispatch_deadline_reminders()
        click.echo(f"Dispatched {count} deadline reminder(s).")

    return app
