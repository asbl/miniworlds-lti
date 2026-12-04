"""Der Dienst selbst: OIDC-Start, Launch-Prüfung, Antwort. Kein Speicher, keine Datenbank, kein Cookie."""

from __future__ import annotations

import html
import json
import logging
import secrets
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

from fastapi import FastAPI, Form, HTTPException, Query, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .assertion import make_assertion
from .config import Settings, load_settings
from .pseudonym import binding_key
from .keys import load_private_key, public_jwks
from .state import open_sealed, seal
from .verify import LEARNER, TEACHER, JwksCache, LaunchError, verify_launch

LOG = logging.getLogger("miniworlds-lti")

# Manifest für den Cross-Repo-Kompatibilitätscheck (scripts/check_compatibility.py im Editor-Repository).
MANIFEST = json.loads((Path(__file__).resolve().parent / "compatibility.json").read_text())

SECURITY_HEADERS = {
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; base-uri 'none'; form-action 'none'",
    "Cache-Control": "no-store",
}


def create_app(settings: Settings | None = None, keys=None) -> FastAPI:
    settings = settings or load_settings()
    app = FastAPI(title="miniworlds lti", docs_url=None, redoc_url=None)
    app.state.settings = settings
    private_key = load_private_key(settings.tool_key_pem) if settings.tool_key_pem.strip() else None
    # Der eigene Schlüssel signiert nichts, er wird nur unter `/jwks` veröffentlicht. Geprüft wird
    # immer gegen die Schlüssel der Plattform — auch wenn `LTI_TOOL_KEY` gesetzt ist.
    app.state.keys = keys or JwksCache(settings.jwks_ttl_seconds)

    def page(title: str, body: str, status: int = 200) -> Response:
        markup = (
            "<!doctype html><html lang='de'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f"<title>{html.escape(title)}</title></head><body><h1>{html.escape(title)}</h1>{body}</body></html>"
        )
        return HTMLResponse(markup, status_code=status, headers=SECURITY_HEADERS)

    @app.get("/health")
    def health() -> JSONResponse:
        return JSONResponse(
            {"ok": True, "service": "miniworlds-lti", "stores": "none",
             "school_year": settings.school_year(datetime.now(timezone.utc))},
            headers=SECURITY_HEADERS,
        )

    @app.get("/jwks")
    def jwks() -> JSONResponse:
        if private_key is None:
            return JSONResponse({"keys": []}, headers=SECURITY_HEADERS)
        return JSONResponse(public_jwks(private_key, settings.tool_kid), headers=SECURITY_HEADERS)

    @app.get("/compatibility.json")
    def compatibility() -> JSONResponse:
        return JSONResponse(MANIFEST, headers=SECURITY_HEADERS)

    def initiate_login(
        iss: str,
        login_hint: str,
        target_link_uri: str,
        client_id: str,
        lti_deployment_id: str,
        lti_message_hint: str,
    ) -> Response:
        platform = settings.platform(iss)
        if platform is None:
            raise HTTPException(400, "unbekannte Plattform")
        if client_id != platform.client_id:
            raise HTTPException(400, "Kennung des Werkzeugs passt nicht")
        if lti_deployment_id not in platform.deployment_ids:
            raise HTTPException(400, "unbekannter Einsatz")
        if not target_link_uri.startswith(settings.base_url + "/"):
            raise HTTPException(400, "Zieladresse passt nicht zu diesem Werkzeug")
        nonce = secrets.token_urlsafe(24)
        state = seal(
            key=settings.state_key,
            nonce=nonce,
            issuer=iss,
            target=target_link_uri,
            hint=lti_message_hint or None,
            ttl_seconds=settings.state_ttl_seconds,
        )
        query = urlencode({
            "scope": "openid",
            "response_type": "id_token",
            "client_id": platform.client_id,
            "redirect_uri": f"{settings.base_url}/lti/launch",
            "login_hint": login_hint,
            "state": state,
            "response_mode": "form_post",
            "nonce": nonce,
            "prompt": "none",
            "lti_message_hint": lti_message_hint,
        })
        return RedirectResponse(f"{platform.auth_login_url}?{query}", status_code=302, headers=SECURITY_HEADERS)

    @app.get("/lti/login")
    def login_query(
        iss: str = Query(default=""),
        login_hint: str = Query(default=""),
        target_link_uri: str = Query(default=""),
        client_id: str = Query(default=""),
        lti_deployment_id: str = Query(default=""),
        lti_message_hint: str = Query(default=""),
    ) -> Response:
        return initiate_login(iss, login_hint, target_link_uri, client_id, lti_deployment_id, lti_message_hint)

    @app.post("/lti/login")
    def login_form(
        iss: str = Form(default=""),
        login_hint: str = Form(default=""),
        target_link_uri: str = Form(default=""),
        client_id: str = Form(default=""),
        lti_deployment_id: str = Form(default=""),
        lti_message_hint: str = Form(default=""),
    ) -> Response:
        return initiate_login(iss, login_hint, target_link_uri, client_id, lti_deployment_id, lti_message_hint)

    @app.post("/lti/launch")
    async def launch(id_token: str = Form(default=""), state: str = Form(default=""),
                     error: str = Form(default=""), error_description: str = Form(default="")) -> Response:
        if error:
            LOG.info("launch refused: reason=%s", html.escape(error))
            return page("Start nicht möglich", "<p>Moodle hat den Start abgelehnt.</p>", status=400)
        sealed = open_sealed(settings.state_key, state)
        if sealed is None:
            raise HTTPException(400, "Zustand fehlt oder ist abgelaufen — bitte in Moodle neu starten.")
        try:
            launch = await verify_launch(id_token=id_token, state=sealed, settings=settings, keys=app.state.keys)
        except LaunchError as failure:
            LOG.info("launch refused: code=%s issuer=%s", failure.code, sealed.issuer)
            return _refused(page, failure)
        if launch.mode == LEARNER:
            try:
                target = weiter(launch, settings)
            except LaunchError as failure:
                LOG.info("launch refused: code=%s issuer=%s", failure.code, launch.issuer)
                return _refused(page, failure)
            # Direkt weiterleiten: ein Zwischenschritt „Weiter im Editor“ wäre ein zweiter Klick
            # und würde die Zusicherung unnötig lange im Browser sichtbar lassen.
            return RedirectResponse(target, status_code=302, headers=SECURITY_HEADERS)
        if launch.mode == TEACHER:
            return page("Für Lehrkräfte",
                        f"<p>Projekte und Codes entstehen im Lehrerbereich:</p>"
                        f"<p><a rel='noreferrer' href='{html.escape(settings.backend_url)}/teacher'>{html.escape(settings.backend_url)}</a></p>")
        return page("Ohne Anmeldung gestartet",
                    f"<p>Moodle hat keine Kennung mitgeschickt. Bitte den eigenen Projektcode eingeben:</p>"
                    f"<p><a rel='noreferrer' href='{html.escape(settings.editor_url)}/?project-code=1'>Editor öffnen</a></p>")

    return app


def weiter(launch, settings: Settings) -> str:
    """Ziel im Editor: mit Zusicherung im Fragment, damit kein Server sie je zu sehen bekommt.

    Fehlt etwas, wird der Start abgewiesen. Auf keinen Fall darf daraus ein stiller Sprung
    in den normalen Editor werden: der würde auf einem Schulrechner das zuletzt benutzte
    Projekt öffnen, also möglicherweise das eines anderen Kindes.
    """
    link = str((launch.custom or {}).get("link") or "").strip()
    if not link:
        raise LaunchError(400, "missing_link")
    if not launch.binding:
        raise LaunchError(400, "missing_binding")
    if not settings.bridge_secret:
        raise LaunchError(503, "bridge_not_configured")
    token = make_assertion(secret=settings.bridge_secret, binding=binding_key(launch.binding), link=link)
    return f"{settings.editor_url}/#lti={quote(token, safe='')}"


def _refused(page, failure: LaunchError) -> Response:
    text = {
        "bad_token": "Das Token ist nicht gültig.",
        "bad_nonce": "Die Anfrage passt nicht zum Start.",
        "bad_azp": "Das Token gehört zu einem anderen Werkzeug.",
        "bad_deployment": "Dieser Einsatz ist nicht freigegeben.",
        "bad_state": "Der Zustand ist abgelaufen.",
        "unknown_key": "Der Schlüssel der Plattform ist unbekannt.",
        "keys_unreachable": "Die Plattform ist gerade nicht erreichbar.",
        "missing_link": "In dieser Moodle-Aktivität fehlt der benutzerdefinierte Parameter link=<Projektcode>. Bitte die Lehrkraft fragen.",
        "missing_binding": "Moodle hat keine stabile Personen-Kennung mitgeschickt. Bitte den eigenen Projektcode eingeben.",
        "bridge_not_configured": "Der Moodle-Zugang ist auf dem Server nicht eingerichtet. Bitte die Lehrkraft fragen.",
        "salt_missing": "Der Dienst ist für das laufende Schuljahr noch nicht eingerichtet. Bitte die Lehrkraft fragen.",
    }.get(failure.code, "Der Start konnte nicht geprüft werden.")
    return page("Start nicht möglich", f"<p>{html.escape(text)}</p>", status=failure.status)
