"""Pseudonym statt Personenkennung: aus der Moodle-Kennung wird ein Wert, den niemand zurückrechnen kann."""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime


def pseudonym(*, salt: str, issuer: str, deployment_id: str, context_id: str, subject: str) -> str:
    """`HMAC-SHA256` über Plattform, Einsatz, Kurs und `sub`. Stabil über Geräte und Tage, mit dem Salz
    des Schuljahres vergessen — im Dienst wird nichts davon aufbewahrt."""
    message = "\x1f".join(["1", issuer, deployment_id, context_id, subject]).encode()
    return hmac.new(salt.encode(), message, hashlib.sha256).hexdigest()


def binding_key(value: str) -> str:
    """Zweite Runde für das Backend: auch dort steht nur ein Hash, nie das Pseudonym selbst."""
    return hashlib.sha256(("lti\x1f" + value).encode()).hexdigest()


def school_year_label(now: datetime) -> str:
    """Lesbare Bezeichnung für Protokolle und Fehlermeldungen: 2026 bedeutet „Schuljahr ab 31.07.2026“."""
    year = now.year if (now.month, now.day) >= (7, 31) else now.year - 1
    return f"{year}"
