"""Einstellungen des Dienstes. Alles stammt aus der Umgebung: keine Datenbank, kein Volume, keine Datei."""

from __future__ import annotations

import base64
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone

LOG = logging.getLogger("miniworlds-lti")

DEFAULT_BASE_URL = "https://lti.opencoding.de"
DEFAULT_EDITOR_URL = "https://editor.opencoding.de"
DEFAULT_BACKEND_URL = "https://backend.editor.opencoding.de"
SALT_PREFIX = "LTI_SALT_"


@dataclass(frozen=True)
class Platform:
    """Eine registrierte Moodle-Plattform. Nur Adressen und Kennungen, nichts über Menschen."""

    issuer: str
    client_id: str
    auth_login_url: str
    jwks_url: str
    deployment_ids: frozenset[str]


@dataclass
class Settings:
    base_url: str = DEFAULT_BASE_URL
    editor_url: str = DEFAULT_EDITOR_URL
    backend_url: str = DEFAULT_BACKEND_URL
    tool_key_pem: str = ""
    tool_kid: str = "lti-2026-1"
    state_key: bytes = b""
    bridge_secret: str = ""
    platforms: dict[str, Platform] = field(default_factory=dict)
    salts: dict[int, str] = field(default_factory=dict)
    state_ttl_seconds: int = 300
    clock_skew_seconds: int = 300
    jwks_ttl_seconds: int = 600

    def platform(self, issuer: str) -> Platform | None:
        return self.platforms.get(issuer)

    def school_year(self, now: datetime | None = None) -> int:
        """Schuljahr, das am 31.07. wechselt — derselbe Stichtag wie im Backend (`yearly_reset_point`)."""
        now = now or datetime.now(timezone.utc)
        return now.year if (now.month, now.day) >= (7, 31) else now.year - 1

    def salt(self, now: datetime | None = None) -> str:
        year = self.school_year(now)
        if year not in self.salts:
            raise ValueError(f"{SALT_PREFIX}{year} fehlt. Ohne Salz dieses Schuljahres gibt es kein Pseudonym.")
        return self.salts[year]

    def validate(self) -> None:
        if len(self.state_key) != 32:
            raise ValueError("LTI_STATE_KEY muss 32 Bytes (base64) sein.")
        for name in ("state_ttl_seconds", "clock_skew_seconds", "jwks_ttl_seconds"):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} muss größer als null sein.")
        # Keine Plattform bedeutet „noch nicht registriert“: `/jwks` muss schon antworten, bevor Moodle die
        # Client-Kennung vergibt. Starts werden bis zur Registrierung abgewiesen.
        if not self.platforms:
            LOG.warning("LTI_PLATFORMS ist leer: keine Plattform registriert, alle Starts werden abgewiesen.")
        if not self.salts:
            raise ValueError(f"Kein Schuljahressalz gefunden ({SALT_PREFIX}<jahr>).")
        for url in (self.base_url, self.editor_url, self.backend_url):
            _require_https(url)
        for issuer, platform in self.platforms.items():
            _require_https(issuer)
            _require_https(platform.auth_login_url)
            _require_https(platform.jwks_url)
            if not platform.deployment_ids:
                raise ValueError(f"LTI_PLATFORMS: {issuer} ohne deployment_ids.")
        if self.tool_key_pem.strip():
            from cryptography.hazmat.primitives.serialization import load_pem_private_key

            load_pem_private_key(self.tool_key_pem.encode(), password=None)


def _require_https(url: str) -> None:
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    host = parts.hostname or ""
    local = parts.scheme == "http" and host in {"localhost", "127.0.0.1", "::1"}
    if not parts.hostname or (parts.scheme not in {"https", "http"}) or (parts.scheme == "http" and not local):
        raise ValueError(f"{url} muss eine HTTPS-Adresse sein (lokal auch HTTP).")


def parse_platforms(raw: str) -> dict[str, Platform]:
    """`{"https://moodle.schule.de": {"client_id": ..., "auth_login_url": ..., "jwks_url": ..., "deployment_ids": [...]}}`"""
    data = json.loads(raw)
    out: dict[str, Platform] = {}
    for issuer, entry in data.items():
        deployments = entry.get("deployment_ids") or []
        out[issuer] = Platform(
            issuer=issuer,
            client_id=entry["client_id"],
            auth_login_url=entry["auth_login_url"],
            jwks_url=entry["jwks_url"],
            deployment_ids=frozenset(str(d) for d in deployments),
        )
    return out


def parse_salts(environ: dict[str, str] | None = None) -> dict[int, str]:
    env = os.environ if environ is None else environ
    salts: dict[int, str] = {}
    for key, value in env.items():
        if not key.startswith(SALT_PREFIX):
            continue
        rest = key[len(SALT_PREFIX):]
        if not rest.isdigit():
            continue
        if value.strip():
            salts[int(rest)] = value.strip()
    return salts


def load_settings(environ: dict[str, str] | None = None) -> Settings:
    env = os.environ if environ is None else environ
    settings = Settings(
        base_url=env.get("LTI_BASE_URL", DEFAULT_BASE_URL).rstrip("/"),
        editor_url=env.get("EDITOR_URL", DEFAULT_EDITOR_URL).rstrip("/"),
        backend_url=env.get("BACKEND_URL", DEFAULT_BACKEND_URL).rstrip("/"),
        tool_key_pem=env.get("LTI_TOOL_KEY", ""),
        tool_kid=env.get("LTI_TOOL_KID", "lti-2026-1"),
        state_key=base64.b64decode(env.get("LTI_STATE_KEY", "")),
        bridge_secret=env.get("LTI_BRIDGE_SECRET", ""),
        platforms=parse_platforms(env["LTI_PLATFORMS"]) if env.get("LTI_PLATFORMS") else {},
        salts=parse_salts(env),
        state_ttl_seconds=int(env.get("LTI_STATE_TTL_SECONDS", "300")),
        clock_skew_seconds=int(env.get("LTI_CLOCK_SKEW_SECONDS", "300")),
        jwks_ttl_seconds=int(env.get("LTI_JWKS_TTL_SECONDS", "600")),
    )
    settings.validate()
    return settings
