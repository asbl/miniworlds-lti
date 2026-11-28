"""Werkzeug-Schlüssel des Dienstes: nur Signieren eigener Antworten und Veröffentlichen des öffentlichen Teils."""

from __future__ import annotations

import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey


def load_private_key(pem: str) -> RSAPrivateKey:
    key = serialization.load_pem_private_key(pem.encode(), password=None)
    if not isinstance(key, RSAPrivateKey):
        raise ValueError("LTI_TOOL_KEY muss ein RSA-Schlüssel im PEM-Format sein.")
    return key


def public_jwks(private_key: RSAPrivateKey, kid: str) -> dict:
    """JWKS mit genau einem öffentlichen Schlüssel; Moodle liest die Menge bei der Registrierung."""
    numbers = private_key.public_key().public_numbers()
    return {
        "keys": [
            {
                "kty": "RSA",
                "alg": "RS256",
                "use": "sig",
                "kid": kid,
                "n": _b64(numbers.n),
                "e": _b64(numbers.e),
            }
        ]
    }


def _b64(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def generate_private_pem() -> str:
    """Hilfe für die Einrichtung: neuen Schlüssel erzeugen (nie im Dienst selbst nötig)."""
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
