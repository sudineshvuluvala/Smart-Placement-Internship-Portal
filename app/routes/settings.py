from flask import Blueprint, current_app, jsonify, render_template, request, session
from flask_login import current_user
from app.extensions import db
from app.models.system import AISetting, AIUsageLog
from app.services.crypto import decrypt_api_key, encrypt_api_key, mask_api_key
from app.services.gemini_service import test_gemini_connection
from app.services.security import has_active_consent, role_required

settings_bp = Blueprint("settings", __name__)


def _get_or_create_setting(user_id: int) -> AISetting:
    setting = AISetting.query.filter_by(user_id=user_id).first()
    if not setting:
        setting = AISetting(user_id=user_id, key_mode="application", storage_mode="session")
        db.session.add(setting)
        db.session.commit()
    return setting


def _current_masked_personal_key(setting: AISetting) -> str:
    if setting.storage_mode == "persistent" and setting.encrypted_key_reference:
        raw = decrypt_api_key(setting.encrypted_key_reference)
        return mask_api_key(raw)
    sess_key = session.get("personal_gemini_key")
    return mask_api_key(sess_key) if sess_key else ""


@settings_bp.route("/settings/ai-key", methods=["GET", "PUT", "DELETE"])
@role_required("student")
def ai_key_settings():
    """View, configure, or remove personal Gemini API key settings."""
    setting = _get_or_create_setting(current_user.user_id)

    if request.method == "GET":
        last_log = (
            AIUsageLog.query.filter_by(user_id=current_user.user_id)
            .order_by(AIUsageLog.created_at.desc())
            .first()
        )
        return render_template(
            "settings/ai_key.html",
            setting=setting,
            masked_key=_current_masked_personal_key(setting),
            ai_consent=has_active_consent(current_user.user_id, "ai_analysis"),
            last_status=last_log.status if last_log else "Available",
        )

    if request.method == "DELETE":
        session.pop("personal_gemini_key", None)
        setting.encrypted_key_reference = None
        setting.key_mode = "application"
        setting.storage_mode = "session"
        db.session.commit()
        return jsonify({"status": "removed", "key_mode": "application", "masked_key": ""}), 200

    # PUT: update mode / save personal key
    if not has_active_consent(current_user.user_id, "ai_analysis"):
        return jsonify({"error": "Explicit AI consent is required first.", "consent_required": True}), 403

    data = request.get_json(silent=True) or {}
    key_mode = (data.get("key_mode") or "application").strip().lower()
    storage_mode = (data.get("storage_mode") or "session").strip().lower()
    raw_key = (data.get("api_key") or "").strip()

    if key_mode not in ("application", "personal"):
        return jsonify({"error": "Invalid key_mode."}), 400
    if storage_mode not in ("session", "persistent"):
        return jsonify({"error": "Invalid storage_mode."}), 400

    setting.key_mode = key_mode
    setting.storage_mode = storage_mode

    if key_mode == "personal":
        if raw_key:
            if storage_mode == "persistent":
                setting.encrypted_key_reference = encrypt_api_key(raw_key)
                session.pop("personal_gemini_key", None)
            else:
                session["personal_gemini_key"] = raw_key
                setting.encrypted_key_reference = None
        else:
            # Verify a key already exists in the chosen storage
            existing_key = (
                decrypt_api_key(setting.encrypted_key_reference or "")
                if storage_mode == "persistent"
                else session.get("personal_gemini_key")
            )
            if not existing_key:
                return jsonify({"error": "Please enter a personal Gemini API key."}), 400
    db.session.commit()

    return jsonify(
        {
            "status": "saved",
            "key_mode": setting.key_mode,
            "storage_mode": setting.storage_mode,
            "masked_key": _current_masked_personal_key(setting),
        }
    ), 200


@settings_bp.route("/settings/ai-key/test", methods=["POST"])
@role_required("student")
def test_ai_key():
    """Validate a supplied or stored personal Gemini key without saving invalid keys."""
    data = request.get_json(silent=True) or {}
    raw_key = (data.get("api_key") or "").strip()

    if not raw_key:
        setting = _get_or_create_setting(current_user.user_id)
        if setting.key_mode == "personal":
            if setting.storage_mode == "persistent" and setting.encrypted_key_reference:
                raw_key = decrypt_api_key(setting.encrypted_key_reference) or ""
            else:
                raw_key = session.get("personal_gemini_key") or ""
        else:
            raw_key = current_app.config.get("GEMINI_API_KEY") or ""

    model_name = current_app.config.get("GEMINI_MODEL", "")
    status_label, message = test_gemini_connection(raw_key, model_name)
    setting = _get_or_create_setting(current_user.user_id)
    db.session.add(
        AIUsageLog(
            user_id=current_user.user_id,
            feature="key_test",
            key_mode=setting.key_mode,
            status=status_label,
        )
    )
    db.session.commit()
    http_code = 200 if status_label == "Available" else 400
    return jsonify({"status": status_label, "message": message}), http_code
