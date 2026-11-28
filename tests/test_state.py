from __future__ import annotations

import time

from app.state import open_sealed, seal

KEY = b"0123456789abcdef0123456789abcdef"
OTHER = b"fedcba9876543210fedcba9876543210"


def test_zustand_kommt_zurueck():
    token = seal(key=KEY, nonce="n1", issuer="https://moodle.schule.de", target="https://lti.opencoding.de/lti/launch", hint="hint-7")
    state = open_sealed(KEY, token)
    assert state and state.nonce == "n1"
    assert state.issuer == "https://moodle.schule.de"
    assert state.target == "https://lti.opencoding.de/lti/launch"
    assert state.hint == "hint-7"


def test_veraenderter_zustand_wird_abgelehnt():
    token = seal(key=KEY, nonce="n1", issuer="i", target="t")
    broken = token[:-4] + ("abcd" if not token.endswith("abcd") else "efgh")
    assert open_sealed(KEY, broken) is None


def test_fremder_schluessel_wird_abgelehnt():
    token = seal(key=KEY, nonce="n1", issuer="i", target="t")
    assert open_sealed(OTHER, token) is None


def test_abgelaufener_zustand_wird_abgelehnt():
    start = time.time()
    token = seal(key=KEY, nonce="n1", issuer="i", target="t", now=start, ttl_seconds=60)
    assert open_sealed(KEY, token, now=start + 30) is not None
    assert open_sealed(KEY, token, now=start + 61) is None
