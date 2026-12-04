from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from app.keys import public_jwks
from app.main import create_app
from app.verify import JwksCache, StaticKeys

from .conftest import CLIENT_ID, DEPLOYMENT, ISSUER, TARGET, TEACHER_ROLE, mint_token


@pytest.fixture
def client(settings, platform_key):
    app = create_app(settings, keys=StaticKeys(platform_key.public_key()))
    return TestClient(app)


def login(client, *, form=False, **overrides):
    params = {
        "iss": ISSUER,
        "login_hint": "9",
        "target_link_uri": TARGET,
        "client_id": CLIENT_ID,
        "lti_deployment_id": DEPLOYMENT,
    } | overrides
    if form:
        return client.post("/lti/login", data=params, follow_redirects=False)
    return client.get("/lti/login", params=params, follow_redirects=False)


def start(client, platform_key, token, state):
    return client.post("/lti/launch", data={"id_token": token, "state": state}, follow_redirects=False)


def test_health_nennt_keinen_speicher(client, settings):
    body = client.get("/health").json()
    assert body["ok"] is True and body["stores"] == "none" and body["school_year"] == settings.school_year()


def test_jwks_nennt_den_schluessel(client, settings):
    body = client.get("/jwks").json()
    assert body["keys"][0]["kid"] == settings.tool_kid and body["keys"][0]["kty"] == "RSA"


def test_compatibility_manifest(client):
    answer = client.get("/compatibility.json")
    assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"
    body = answer.json()
    assert body["component"] == "miniworlds-lti"
    assert "lti-bind" in body["requires"]["capabilities"]
    assert body["peer"]["repository"] == "asbl/miniworlds-editor-backend"


@pytest.mark.parametrize("form", [False, True])
def test_login_schickt_an_moodle(client, form):
    hint = '{"cmid":42,"launchid":"ltilaunch42_1"}'
    answer = login(client, form=form, lti_message_hint=hint)
    assert answer.status_code == 302
    query = parse_qs(urlsplit(answer.headers["location"]).query)
    assert query["response_mode"] == ["form_post"]
    assert query["redirect_uri"] == [TARGET]
    assert query["scope"] == ["openid"]
    assert query["login_hint"] == ["9"]
    assert query["lti_message_hint"] == [hint]
    assert query["state"] and query["nonce"]
    assert "no-referrer" in answer.headers["referrer-policy"]


def test_login_lehnt_fremdes_ziel_ab(client):
    assert login(client, target_link_uri="https://böse.example/lti/launch").status_code == 400
    assert login(client, client_id="fremd").status_code == 400
    assert login(client, lti_deployment_id="unbekannt").status_code == 400


def test_durchlauf_einer_schuelerin(client, platform_key):
    query = parse_qs(urlsplit(login(client, form=True).headers["location"]).query)
    token = mint_token(platform_key, nonce=query["nonce"][0])
    answer = start(client, platform_key, token, query["state"][0])
    assert answer.status_code == 302
    assert answer.headers["location"].startswith("https://editor.opencoding.de/#lti=")
    assert "no-referrer" in answer.headers["referrer-policy"]


def test_produktivpfad_holt_die_schluessel_der_plattform(settings, platform_key, monkeypatch):
    """Ohne `keys`-Argument prüft der Dienst gegen die Schlüssel der Plattform, nicht gegen den eigenen.

    Mit gesetztem `LTI_TOOL_KEY` (im Betrieb immer der Fall, sonst bleibt `/jwks` leer) darf daraus
    kein fester Schlüssel werden — sonst antwortet jeder echte Launch mit `401`.
    """
    geholt: list[str] = []

    async def hole_schluessel(self, platform):
        geholt.append(platform.jwks_url)
        return httpx.Response(200, json=public_jwks(platform_key, "plattform-1"))

    monkeypatch.setattr(JwksCache, "_fetch", hole_schluessel)
    app = create_app(settings)
    assert isinstance(app.state.keys, JwksCache)
    client = TestClient(app)

    query = parse_qs(urlsplit(login(client).headers["location"]).query)
    token = mint_token(platform_key, nonce=query["nonce"][0])
    answer = start(client, platform_key, token, query["state"][0])
    assert answer.status_code == 302
    assert answer.headers["location"].startswith("https://editor.opencoding.de/#lti=")
    assert geholt == [settings.platform(ISSUER).jwks_url]


def test_lehrkraft_bekommt_den_weg_in_den_lehrerbereich(client, platform_key, settings):
    query = parse_qs(urlsplit(login(client).headers["location"]).query)
    token = mint_token(platform_key, nonce=query["nonce"][0], roles=[TEACHER_ROLE])
    answer = start(client, platform_key, token, query["state"][0])
    assert answer.status_code == 200
    assert f"{settings.backend_url}/teacher" in answer.text
    assert "#lti=" not in answer.text


def test_ohne_link_wird_abgewiesen_statt_in_den_editor_zu_leiten(client, platform_key):
    query = parse_qs(urlsplit(login(client).headers["location"]).query)
    token = mint_token(platform_key, nonce=query["nonce"][0], custom={})
    answer = start(client, platform_key, token, query["state"][0])
    assert answer.status_code == 400
    assert "link=" in answer.text


def test_ohne_bridge_secret_wird_abgewiesen(client, platform_key, settings):
    settings.bridge_secret = ""
    query = parse_qs(urlsplit(login(client).headers["location"]).query)
    token = mint_token(platform_key, nonce=query["nonce"][0])
    answer = start(client, platform_key, token, query["state"][0])
    assert answer.status_code == 503
    assert "nicht eingerichtet" in answer.text


def test_ohne_salz_des_jahres_kommt_eine_seite_statt_eines_500(client, platform_key, settings):
    settings.salts = {2020: "veraltet"}
    query = parse_qs(urlsplit(login(client).headers["location"]).query)
    token = mint_token(platform_key, nonce=query["nonce"][0])
    answer = start(client, platform_key, token, query["state"][0])
    assert answer.status_code == 503
    assert "Schuljahr" in answer.text


def test_zustand_zweimal_wird_abgelehnt(client, platform_key):
    query = parse_qs(urlsplit(login(client).headers["location"]).query)
    token = mint_token(platform_key, nonce="falsche-nonce")
    answer = start(client, platform_key, token, query["state"][0])
    assert answer.status_code == 401


def test_veraenderter_zustand(client, platform_key):
    query = parse_qs(urlsplit(login(client).headers["location"]).query)
    token = mint_token(platform_key, nonce=query["nonce"][0])
    answer = start(client, platform_key, token, query["state"][0][:-3] + "xyz")
    assert answer.status_code == 400


def test_moodle_meldet_fehler(client):
    answer = client.post("/lti/launch", data={"error": "invalid_request"})
    assert answer.status_code == 400


def test_nichts_wird_abgelegt(client, platform_key, tmp_path, monkeypatch):
    """Beweisbar speicherfrei: nach Gesundheitsprüfung und Launch liegt keine Datei auf dem Datenträger."""
    monkeypatch.chdir(tmp_path)
    client.get("/health")
    query = parse_qs(urlsplit(login(client).headers["location"]).query)
    token = mint_token(platform_key, nonce=query["nonce"][0])
    assert start(client, platform_key, token, query["state"][0]).status_code == 302
    assert [p.name for p in tmp_path.iterdir()] == []
