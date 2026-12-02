from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest

from app.assertion import make_assertion
from app.main import weiter
from app.pseudonym import binding_key
from app.verify import LaunchError


def gegenseite(secret: str, token: str):
    """Prüfen wie das Backend (`app.security.verify_lti_assertion`) — gegen Wegdriften der Formate."""
    try:
        body, sig = token.split(".")
        if not hmac.compare_digest(sig, hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()):
            return None
        return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except Exception:
        return None


def test_zusicherung_liest_wie_das_backend(settings):
    token = make_assertion(secret="bruecke", binding="abc123", link="KODE-1")
    claims = gegenseite("bruecke", token)
    assert claims and claims["b"] == "abc123" and claims["l"] == "KODE-1"
    assert claims["e"] > int(time.time())


def test_falsches_secret_faellt_auf():
    token = make_assertion(secret="richtig", binding="abc123", link="KODE-1")
    assert gegenseite("falsch", token) is None


def test_abgelaufene_zusicherung(settings):
    start = time.time() - 600
    token = make_assertion(secret="bruecke", binding="b", link="l", minutes=1, now=start)
    claims = gegenseite("bruecke", token)
    assert claims["e"] < int(time.time())


def test_goldener_wert_bleibt_stabil():
    """Derselbe Zeitpunkt und dasselbe Secret ergeben immer denselben Text (Formatvertrag mit dem Backend)."""
    token = make_assertion(secret="bruecke", binding="b7", link="KODE-1", now=1_800_000_000)
    assert token == "eyJiIjoiYjciLCJsIjoiS09ERS0xIiwiZSI6MTgwMDAwMDA2MH0.b83ae815bb64a7b8ec7f7412a03f195ddcf04e31a504f8d343adfb0714baa00e"


def test_weiter_link_traegt_die_zusicherung_im_fragment(settings):
    class Probe:
        binding = "9f" * 32
        custom = {"link": "KODE-1"}

    url = weiter(Probe(), settings)
    assert url.startswith("https://editor.opencoding.de/#lti=")
    token = url.split("#lti=")[1]
    claims = gegenseite(settings.bridge_secret, token)
    assert claims["b"] == binding_key("9f" * 32)
    assert claims["l"] == "KODE-1"


def test_ohne_link_wird_abgewiesen(settings):
    class Probe:
        binding = "9f" * 32
        custom = {}

    with pytest.raises(LaunchError) as failure:
        weiter(Probe(), settings)
    assert failure.value.code == "missing_link"


def test_ohne_bridge_secret_wird_abgewiesen(settings):
    settings.bridge_secret = ""

    class Probe:
        binding = "9f" * 32
        custom = {"link": "KODE-1"}

    with pytest.raises(LaunchError) as failure:
        weiter(Probe(), settings)
    assert failure.value.code == "bridge_not_configured"
