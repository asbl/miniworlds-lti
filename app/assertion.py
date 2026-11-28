"""Zusicherung für das Backend: Format wie dessen eigene Tokens — `base64url(JSON)` plus HMAC-SHA256.

Ansprüche: `b` = Bindungsschlüssel (Hash des Pseudonyms), `l` = Kurs-Link aus dem Moodle-Parameter,
`e` = Ablauf in Sekunden. Das Backend prüft sie mit `verify_lti_assertion` und antwortet wie bei `/claim`.
Der Dienst selbst behält nichts davon.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

DEFAULT_MINUTES = 1


def make_assertion(*, secret: str, binding: str, link: str, minutes: int = DEFAULT_MINUTES,
                   now: float | None = None) -> str:
    expires = int(now if now is not None else time.time()) + minutes * 60
    body = base64.urlsafe_b64encode(
        json.dumps({"b": binding, "l": link, "e": expires}, separators=(",", ":")).encode()
    ).rstrip(b"=").decode()
    signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"
