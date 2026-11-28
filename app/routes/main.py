from flask import Blueprint, jsonify, redirect, render_template, url_for
from flask_login import current_user, login_required

main_bp = Blueprint("main", __name__)


@main_bp.route("/health")
def health():
    """Container and load-balancer health-check endpoint."""
    return jsonify({"status": "ok"}), 200


@main_bp.route("/")
def index():
    """Public landing page."""
    return render_template("index.html")


@main_bp.route("/privacy")
def privacy():
    """Privacy notice aligned with India's DPDP Act 2023."""
    return render_template("privacy.html")


@main_bp.route("/dashboard")
@login_required
def dashboard():
    """Redirect authenticated user to their role-specific dashboard."""
    if current_user.role == "admin":
        return redirect(url_for("admin.dashboard"))
    if current_user.role == "recruiter":
        return redirect(url_for("recruiter.dashboard"))
    return redirect(url_for("student.dashboard"))
