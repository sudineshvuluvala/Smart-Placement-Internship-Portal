from types import SimpleNamespace
from app.extensions import db
from app.models.identity import ConsentLog
from app.models.system import AISetting
from app.services import gemini_service
from app.services.crypto import decrypt_api_key, encrypt_api_key, mask_api_key
from tests.conftest import extract_csrf, login_as


class _MockModels:
    def __init__(self, handler):
        self._handler = handler

    def generate_content(self, **kwargs):
        return self._handler(**kwargs)


class _MockClient:
    def __init__(self, handler):
        self.models = _MockModels(handler)


def test_fernet_roundtrip_and_masking(app):
    raw = "AIzaSyExampleSecretKey123456"
    enc = encrypt_api_key(raw)
    assert raw not in enc
    assert decrypt_api_key(enc) == raw
    masked = mask_api_key(raw)
    assert masked.startswith("AIza")
    assert masked.endswith("3456")
    assert "ExampleSecret" not in masked


def test_personal_key_lifecycle_session_persistent_test_and_remove(app, client, student_user, monkeypatch):
    login_as(client, "alice@example.edu", "StrongPass123!")
    csrf = extract_csrf(client.get("/settings/ai-key").data)

    # Blocked without consent
    no_consent = client.put(
        "/settings/ai-key",
        json={"key_mode": "personal", "storage_mode": "session", "api_key": "AIzaTestKey12345"},
        headers={"X-CSRFToken": csrf},
    )
    assert no_consent.status_code == 403

    # Grant consent
    db.session.add(
        ConsentLog(user_id=student_user.user_id, purpose="ai_analysis", policy_version="1.0", granted=True)
    )
    db.session.commit()

    # Save session-only key (not stored in DB encrypted column)
    raw_key = "AIzaPersonalKey987654"
    put_sess = client.put(
        "/settings/ai-key",
        json={"key_mode": "personal", "storage_mode": "session", "api_key": raw_key},
        headers={"X-CSRFToken": csrf},
    )
    assert put_sess.status_code == 200
    assert raw_key not in put_sess.get_data(as_text=True)
    setting = AISetting.query.filter_by(user_id=student_user.user_id).first()
    assert setting.key_mode == "personal"
    assert setting.encrypted_key_reference is None

    # Save encrypted persistent key
    put_pers = client.put(
        "/settings/ai-key",
        json={"key_mode": "personal", "storage_mode": "persistent", "api_key": raw_key},
        headers={"X-CSRFToken": csrf},
    )
    assert put_pers.status_code == 200
    db.session.refresh(setting)
    assert setting.encrypted_key_reference is not None
    assert raw_key not in setting.encrypted_key_reference
    assert decrypt_api_key(setting.encrypted_key_reference) == raw_key

    # UI page never displays raw key
    page = client.get("/settings/ai-key")
    assert raw_key.encode() not in page.data
    assert b"AIza" in page.data

    # Test connection (mocked valid & invalid)
    monkeypatch.setattr(
        gemini_service.genai,
        "Client",
        lambda api_key=None: _MockClient(lambda **kw: SimpleNamespace(text="OK")),
    )
    test_ok = client.post(
        "/settings/ai-key/test",
        json={"api_key": raw_key},
        headers={"X-CSRFToken": csrf},
    )
    assert test_ok.status_code == 200
    assert test_ok.get_json()["status"] == "Available"

    # Remove key
    del_resp = client.delete("/settings/ai-key", headers={"X-CSRFToken": csrf})
    assert del_resp.status_code == 200
    db.session.refresh(setting)
    assert setting.key_mode == "application"
    assert setting.encrypted_key_reference is None
