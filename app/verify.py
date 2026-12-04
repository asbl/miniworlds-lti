"""Prüfen des LTI-1.3-Launchs. Alles Nötige steht im Token und im `state`; es wird nichts gespeichert."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import jwt

from .config import Settings
from .pseudonym import pseudonym
from .state import SealedState

CLAIM_MESSAGE_TYPE = "https://purl.imsglobal.org/spec/lti/claim/message_type"
CLAIM_VERSION = "https://purl.imsglobal.org/spec/lti/claim/version"
CLAIM_DEPLOYMENT_ID = "https://purl.imsglobal.org/spec/lti/claim/deployment_id"
CLAIM_TARGET_LINK_URI = "https://purl.imsglobal.org/spec/lti/claim/target_link_uri"
CLAIM_ROLES = "https://purl.imsglobal.org/spec/lti/claim/roles"
CLAIM_CONTEXT = "https://purl.imsglobal.org/spec/lti/claim/context"
CLAIM_RESOURCE_LINK = "https://purl.imsglobal.org/spec/lti/claim/resource_link"
CLAIM_CUSTOM = "https://purl.imsglobal.org/spec/lti/claim/custom"

MESSAGE_RESOURCE_LINK = "LtiResourceLinkRequest"
LTI_VERSION = "1.3.0"

LEARNER = "learner"
TEACHER = "teacher"
ANONYMOUS = "anonymous"

STAFF_MARKERS = ("#Instructor", "Instructor#", "#Administrator", "#ContentDeveloper", "#Manager")


class LaunchError(Exception):
    """Ein Launch, der nicht bedient wird. `status` ist die Antwort an Moodle, `code` der Grund im Protokoll."""

    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class Launch:
    mode: str
    target: str
    issuer: str
    client_id: str
    deployment_id: str
    context_id: str | None
    resource_link_id: str | None
    custom: dict[str, str] = field(default_factory=dict)
    binding: str | None = None


class StaticKeys:
    """Für Tests und eigene Plattformen: ein fester öffentlicher Schlüssel, statt ihn zu holen."""

    def __init__(self, key):
        self.key = key

    async def public_key(self, platform, kid: str | None):
        return self.key


class JwksCache:
    """Öffentliche Schlüssel der Plattform — im Arbeitsspeicher und sonst nirgends."""

    def __init__(self, ttl_seconds: float = 600.0, min_refetch_seconds: float = 10.0, client=None):
        self.ttl_seconds = ttl_seconds
        self.min_refetch_seconds = min_refetch_seconds
        self._client = client
        self._entries: dict[str, tuple[float, dict[str, object]]] = {}

    async def public_key(self, platform, kid: str | None):
        fetched_at, known = self._entries.get(platform.issuer, (0.0, {}))
        fresh = fetched_at and (time.time() - fetched_at) < self.ttl_seconds
        if kid in known:
            return known[kid]
        if fresh and (time.time() - fetched_at) < self.min_refetch_seconds:
            raise LaunchError(401, "unknown_key")
        response = await self._client.get(platform.jwks_url) if self._client else await self._fetch(platform)
        if response.status_code != 200:
            raise LaunchError(401, "keys_unreachable")
        keys: dict[str, object] = {}
        for entry in (response.json().get("keys") or []):
            try:
                keys[str(entry["kid"])] = jwt.algorithms.RSAAlgorithm.from_jwk(entry)
            except (KeyError, ValueError):
                continue
        self._entries[platform.issuer] = (time.time(), keys)
        if kid not in keys:
            raise LaunchError(401, "unknown_key")
        return keys[kid]

    async def _fetch(self, platform):
        import httpx

        async with httpx.AsyncClient(timeout=5.0) as client:
            return await client.get(platform.jwks_url)


async def verify_launch(*, id_token: str, state: SealedState, settings: Settings, keys,
                        now: float | None = None) -> Launch:
    """Prüft Signatur, Empfänger, Ablauf, Nonce, Einsatz und Nachrichtenart — und nichts davon bleibt."""
    platform = settings.platform(state.issuer)
    if platform is None:
        raise LaunchError(400, "unknown_issuer")
    try:
        kid = jwt.get_unverified_header(id_token).get("kid")
        public_key = await keys.public_key(platform, kid)
        claims = jwt.decode(
            id_token,
            key=public_key,
            algorithms=["RS256"],
            audience=platform.client_id,
            issuer=platform.issuer,
            leeway=settings.clock_skew_seconds,
            options={"require": ["exp", "iat", "iss", "aud", "nonce"]},
        )
    except LaunchError:
        raise
    except Exception:  # Signatur, Empfänger, Ablauf — PyJWT nennt keine Einzelheiten nach außen
        raise LaunchError(401, "bad_token") from None

    azp = claims.get("azp")
    if azp and azp != platform.client_id:
        raise LaunchError(401, "bad_azp")
    if claims.get("nonce") != state.nonce:
        raise LaunchError(401, "bad_nonce")
    deployment_id = str(claims.get(CLAIM_DEPLOYMENT_ID) or "")
    if deployment_id not in platform.deployment_ids:
        raise LaunchError(401, "bad_deployment")
    if claims.get(CLAIM_MESSAGE_TYPE) != MESSAGE_RESOURCE_LINK:
        raise LaunchError(400, "bad_message_type")
    if claims.get(CLAIM_VERSION) != LTI_VERSION:
        raise LaunchError(400, "bad_version")
    target = str(claims.get(CLAIM_TARGET_LINK_URI) or "")
    if not target or target != state.target:
        raise LaunchError(400, "bad_target")

    roles = [str(role) for role in (claims.get(CLAIM_ROLES) or [])]
    subject = claims.get("sub")
    if subject is None:
        mode = ANONYMOUS
    elif any(marker in role for role in roles for marker in STAFF_MARKERS):
        mode = TEACHER
    else:
        mode = LEARNER

    context = claims.get(CLAIM_CONTEXT) or {}
    resource_link = claims.get(CLAIM_RESOURCE_LINK) or {}
    binding = None
    if mode == LEARNER:
        try:
            salt = settings.salt()
        except ValueError:  # Schuljahreswechsel ohne neues Salz: Absage statt Absturz
            raise LaunchError(503, "salt_missing") from None
        binding = pseudonym(
            salt=salt,
            issuer=platform.issuer,
            deployment_id=deployment_id,
            context_id=str(context.get("id") or ""),
            subject=str(subject),
        )

    return Launch(
        mode=mode,
        target=target,
        issuer=platform.issuer,
        client_id=platform.client_id,
        deployment_id=deployment_id,
        context_id=(str(context.get("id")) if context.get("id") else None),
        resource_link_id=(str(resource_link.get("id")) if resource_link.get("id") else None),
        custom={str(k): str(v) for k, v in (claims.get(CLAIM_CUSTOM) or {}).items()},
        binding=binding,
    )
