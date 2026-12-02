from __future__ import annotations

import base64
import json

import pytest

from app.config import Settings, load_settings
from app.keys import generate_private_pem


def env(tmp_path, **overrides):
    """Minimale gültige Umgebung; Geheimnisse kommen aus Dateien wie bei Docker Secrets."""
    (tmp_path / "tool.pem").write_text(generate_private_pem(), encoding="utf-8")
    (tmp_path / "state").write_text(base64.b64encode(b"x" * 32).decode(), encoding="utf-8")
    (tmp_path / "bridge").write_text("bruecke", encoding="utf-8")
    year = Settings().school_year()
    base = {
        "LTI_BASE_URL": "https://lti.opencoding.de",
        "EDITOR_URL": "https://editor.opencoding.de",
        "BACKEND_URL": "https://backend.editor.opencoding.de",
        "LTI_TOOL_KEY_FILE": str(tmp_path / "tool.pem"),
        "LTI_STATE_KEY_FILE": str(tmp_path / "state"),
        "LTI_BRIDGE_SECRET_FILE": str(tmp_path / "bridge"),
        f"LTI_SALT_{year}": "salz",
    }
    base.update(overrides)
    return base


def test_liest_geheimnisse_aus_dateien(tmp_path):
    settings = load_settings(env(tmp_path))
    assert settings.tool_key_pem.startswith("-----BEGIN PRIVATE KEY-----")
    assert settings.state_key == b"x" * 32
    assert settings.bridge_secret == "bruecke"


def test_datei_hat_vorrang_vor_umgebungsvariable(tmp_path):
    settings = load_settings(env(tmp_path, LTI_TOOL_KEY="kein-schluessel"))
    assert settings.tool_key_pem.startswith("-----BEGIN PRIVATE KEY-----")


def test_fehlende_datei_nennt_den_namen(tmp_path):
    with pytest.raises(ValueError, match="LTI_TOOL_KEY_FILE"):
        load_settings(env(tmp_path, LTI_TOOL_KEY_FILE=str(tmp_path / "fehlt.pem")))


def test_mehrzeiliger_schluessel_als_einzeiliger_env_wert(tmp_path):
    pem = generate_private_pem()
    settings = load_settings(env(tmp_path, LTI_TOOL_KEY=pem.replace("\n", "\\n"), LTI_TOOL_KEY_FILE=""))
    assert settings.tool_key_pem == pem


def test_platzhalter_salz_wird_abgelehnt(tmp_path):
    year = Settings().school_year()
    with pytest.raises(ValueError, match="Platzhalter"):
        load_settings(env(tmp_path, **{f"LTI_SALT_{year}": "BITTE_ERSETZEN"}))


def test_salz_des_laufenden_jahres_fehlt_verhindert_den_start(tmp_path):
    """Am 31.07. wechselt das Schuljahr: ohne neues Salz darf der Dienst nicht starten."""
    year = Settings().school_year()
    with pytest.raises(ValueError, match=f"LTI_SALT_{year}"):
        load_settings(env(tmp_path, **{f"LTI_SALT_{year}": "", f"LTI_SALT_{year - 1}": "salz-vorjahr"}))


def test_kaputtes_plattform_json_nennt_den_grund(tmp_path):
    with pytest.raises(ValueError, match="LTI_PLATFORMS"):
        load_settings(env(tmp_path, LTI_PLATFORMS="{kein json"))


def test_plattformen_aus_datei(tmp_path):
    platforms = {
        "https://moodle.schule.de": {
            "client_id": "miniworlds",
            "auth_login_url": "https://moodle.schule.de/mod/lti/auth.php",
            "jwks_url": "https://moodle.schule.de/mod/lti/certs.php",
            "deployment_ids": ["schule-1"],
        }
    }
    path = tmp_path / "platforms.json"
    path.write_text(json.dumps(platforms), encoding="utf-8")
    settings = load_settings(env(tmp_path, LTI_PLATFORMS_FILE=str(path)))
    platform = settings.platform("https://moodle.schule.de")
    assert platform is not None
    assert platform.client_id == "miniworlds"
    assert platform.deployment_ids == frozenset({"schule-1"})
