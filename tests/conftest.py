from __future__ import annotations

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.config import Platform, Settings
from app.keys import generate_private_pem
from app.state import open_sealed, seal
from app.verify import (
    CLAIM_CONTEXT,
    CLAIM_CUSTOM,
    CLAIM_DEPLOYMENT_ID,
    CLAIM_MESSAGE_TYPE,
    CLAIM_RESOURCE_LINK,
    CLAIM_ROLES,
    CLAIM_TARGET_LINK_URI,
    CLAIM_VERSION,
    StaticKeys,
)

ISSUER = "https://moodle.schule.de"
CLIENT_ID = "miniworlds"
DEPLOYMENT = "schule-1"
TARGET = "https://lti.opencoding.de/lti/launch"
LEARNER_ROLE = "http://purl.imsglobal.org/vocab/lis/v2/membership#Learner"
TEACHER_ROLE = "http://purl.imsglobal.org/vocab/lis/v2/membership#Instructor"


@pytest.fixture(scope="session")
def platform_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def settings(platform_key):
    return Settings(
        base_url="https://lti.opencoding.de",
        editor_url="https://editor.opencoding.de",
        backend_url="https://backend.editor.opencoding.de",
        tool_key_pem=generate_private_pem(),
        tool_kid="test-1",
        state_key=b"0123456789abcdef0123456789abcdef",
        bridge_secret="bruecke",
        platforms={
            ISSUER: Platform(
                issuer=ISSUER,
                client_id=CLIENT_ID,
                auth_login_url=f"{ISSUER}/mod/lti/auth.php",
                jwks_url=f"{ISSUER}/mod/lti/certs.php",
                deployment_ids=frozenset({DEPLOYMENT}),
            )
        },
        # Mehrere Schuljahre, damit die Tests nicht am 31.07. des laufenden Jahres scheitern.
        salts={year: f"salz-{year}" for year in range(2025, 2041)},
    )


@pytest.fixture
def keys(platform_key):
    return StaticKeys(platform_key.public_key())


def sealed(settings, *, nonce="nonce-1", issuer=ISSUER, target=TARGET, **kwargs):
    """Zustand so, wie `/lti/login` ihn versiegelt und `/lti/launch` ihn wieder öffnet."""
    token = seal(key=settings.state_key, nonce=nonce, issuer=issuer, target=target, **kwargs)
    state = open_sealed(settings.state_key, token)
    assert state is not None
    return state


def mint_token(platform_key, *, nonce="nonce-1", roles=None, subject="4711", minutes=5,
               audience=CLIENT_ID, issuer=ISSUER, deployment=DEPLOYMENT, target=TARGET,
               context_id="kurs-7", resource_link_id="link-9", azure=None,
               message_type="LtiResourceLinkRequest", version="1.3.0", custom=None, now=None):
    now = int(now if now is not None else time.time())
    claims = {
        "iss": issuer,
        "aud": audience,
        "nonce": nonce,
        "iat": now,
        "exp": now + minutes * 60,
        CLAIM_MESSAGE_TYPE: message_type,
        CLAIM_VERSION: version,
        CLAIM_DEPLOYMENT_ID: deployment,
        CLAIM_TARGET_LINK_URI: target,
        CLAIM_ROLES: roles if roles is not None else [LEARNER_ROLE],
        CLAIM_CONTEXT: {"id": context_id},
        CLAIM_RESOURCE_LINK: {"id": resource_link_id},
        CLAIM_CUSTOM: custom if custom is not None else {"link": "KODE-1"},
    }
    if subject is not None:
        claims["sub"] = subject
    if azure is not None:
        claims["azp"] = azure
    return jwt.encode(claims, platform_key, algorithm="RS256", headers={"kid": "plattform-1"})
