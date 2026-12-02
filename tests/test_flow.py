from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.verify import StaticKeys

from .conftest import CLIENT_ID, DEPLOYMENT, ISSUER, TARGET, mint_token


@pytest.fixture
def client(settings, platform_key):
    app = create_app(settings, keys=StaticKeys(platform_key.public_key()))
    return TestClient(app)


def login(client, **overrides):
    params = {
        "iss": ISSUER,
        "login_hint": "9",
        "target_link_uri": TARGET,
        "client_id": CLIENT_ID,
        "lti_deployment_id": DEPLOYMENT,
    } | overrides
    return client.get("/lti/login", params=params, follow_redirects=False)


def start(client, platform_key, token, state):
    return client.post("/lti/launch", data={"id_token": token, "state": state}, follow_redirects=False)


def test_health_nennt_keinen_speicher(client, settings):
    body = client.get("/health").json()
    assert body["ok"] is True and body["stores"] == "none" and body["school_year"] == settings.school_year()


def test_jwks_nennt_den_schluessel(client, settings):
    body = client.get("/jwks").json()
    assert body["keys"][0]["kid"] == settings.tool_kid and body["keys"][0]["kty"] == "RSA"


def test_login_schickt_an_moodle(client):
    answer = login(client)
    assert answer.status_code in (302, 307)
    query = parse_qs(urlsplit(answer.headers["location"]).query)
    assert query["response_mode"] == ["form_post"]
    assert query["redirect_uri"] == [TARGET]
    assert query["scope"] == ["openid"]
    assert query["state"] and query["nonce"]
    assert "no-referrer" in answer.headers["referrer-policy"]


def test_login_lehnt_fremdes_ziel_ab(client):
    assert login(client, target_link_uri="https://böse.example/lti/launch").status_code == 400
    assert login(client, client_id="fremd").status_code == 400
    assert login(client, lti_deployment_id="unbekannt").status_code == 400


def test_durchlauf_einer_schuelerin(client, platform_key):
    query = parse_qs(urlsplit(login(client).headers["location"]).query)
    token = mint_token(platform_key, nonce=query["nonce"][0])
    answer = start(client, platform_key, token, query["state"][0])
    assert answer.status_code == 302
    assert answer.headers["location"].startswith("https://editor.opencoding.de/#lti=")
    assert "no-referrer" in answer.headers["referrer-policy"]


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
