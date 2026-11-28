"""Der Zustand des Anmeldevorgangs reist verschlüsselt im `state`-Parameter: kein Session-Speicher, kein Cookie."""

from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

IV_BYTES = 12


@dataclass(frozen=True)
class SealedState:
    nonce: str
    issuer: str
    target: str
    hint: str | None
    expires_at: float


def seal(*, key: bytes, nonce: str, issuer: str, target: str, hint: str | None = None,
         now: float | None = None, ttl_seconds: int = 300) -> str:
    """Verschlüsselt nonce, Plattform und Ziel in ein kurzes Stück Text für den Rückweg."""
    expires_at = (now if now is not None else time.time()) + ttl_seconds
    payload = json.dumps({"n": nonce, "i": issuer, "t": target, "h": hint, "e": expires_at}).encode()
    iv = os.urandom(IV_BYTES)
    return _encode(iv + AESGCM(key).encrypt(iv, payload, None))


def open_sealed(key: bytes, token: str, now: float | None = None) -> SealedState | None:
    """Gibt den Zustand zurück oder `None`, wenn er verändert, fremd oder abgelaufen ist."""
    try:
        raw = _decode(token)
        data = json.loads(AESGCM(key).decrypt(raw[:IV_BYTES], raw[IV_BYTES:], None))
        state = SealedState(
            nonce=str(data["n"]),
            issuer=str(data["i"]),
            target=str(data["t"]),
            hint=(str(data["h"]) if data.get("h") else None),
            expires_at=float(data["e"]),
        )
    except (InvalidTag, KeyError, TypeError, ValueError):
        return None
    if state.expires_at < (now if now is not None else time.time()):
        return None
    return state


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _decode(token: str) -> bytes:
    return base64.urlsafe_b64decode(token.encode() + b"=" * (-len(token) % 4))
