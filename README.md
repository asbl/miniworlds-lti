# miniworlds-lti

Brücke von Moodle ins eigene miniworlds-Projekt: **LTI 1.3 prüfen und weiterleiten, sonst nichts.**
Der Dienst gehört zu `miniworlds-editor` und `miniworlds-editor-backend` und speichert **keine Daten**:
keine Datenbank, kein Volume, keine Cookies, keine Dateien. Alles Nötige steckt im Token von Moodle und
in einem `state`-Parameter, der seinen Zustand verschlüsselt selbst mitbringt.

Beschreibung und Plan: `docs/lti.md` im Editor-Repository (Stufe 2).

## Einrichten

```bash
python -m venv .venv && . .venv/bin/pip install -q -r requirements.txt   # bzw. pip install -r requirements.txt
python -c "from app.keys import generate_private_pem; print(generate_private_pem())"   # Schlüssel für LTI_TOOL_KEY
python -c "import base64, os; print(base64.b64encode(os.urandom(32)).decode())"        # 32 Bytes für LTI_STATE_KEY
uvicorn app.main:create_app --factory --port 8100
```

Umgebungsvariablen:

| Variable | Bedeutung |
|---|---|
| `LTI_BASE_URL` | eigene Adresse, Vorgabe `https://lti.opencoding.de` |
| `EDITOR_URL` | Ziel der Weiterleitung, Vorgabe `https://editor.opencoding.de` |
| `BACKEND_URL` | Lehrerbereich, Vorgabe `https://backend.editor.opencoding.de` |
| `LTI_PLATFORMS` | JSON je `iss`: `client_id`, `auth_login_url`, `jwks_url`, `deployment_ids` |
| `LTI_TOOL_KEY`, `LTI_TOOL_KID` | eigenes RSA-Schlüsselpaar (PEM) und seine Kennung |
| `LTI_STATE_KEY` | 32 Bytes, base64 — verschlüsselt den `state`-Parameter |
| `LTI_SALT_<jahr>` | Salz je Schuljahr; das Schuljahr wechselt am 31.07. |
| `LTI_BRIDGE_SECRET` | gemeinsamer Schlüssel mit dem Backend (nur diese beiden) |
| `LTI_STATE_TTL_SECONDS` | Vorgabe 300 |

Ohne gültige Werte startet der Dienst nicht: `load_settings()` prüft Adressen, Schlüssellänge,
Plattformen und das Salz des laufenden Schuljahres.

Endpunkte: `GET /health`, `GET /jwks`, `GET /lti/login` (OIDC-Start), `POST /lti/launch` (Form-POST von Moodle).

## Prüfen

```bash
.venv/bin/python -m pytest -q
```

Mitgeprüft wird ausdrücklich, dass nach Gesundheitsprüfung, Login und Launch **keine Datei** entsteht.

## Stand

Schritt A bis D des Plans: Gerüst, Launch-Prüfer, verschlüsselter `state`, Abruf der Plattform-Schlüssel
und die Zusicherung für das Backend (`app/assertion.py`): nach einem geprüften Launch einer Lernenden
enthält der Weiter-Link `#lti=<Zusicherung>`, der Editor (`src/backend/lti.ts`) reicht sie ans Backend
weiter, und `/api/play/lti-bind` antwortet wie bei `/api/claim`. Offen ist allein Schritt E: die Registrierung
im echten Moodle und ein Probelauf mit einer Klasse.

Das Format der Zusicherung ist durch zwei Prüfungen festgehalten: einen **goldenen Wert** hier und
dessen Prüfung im Backend (`tests/test_lti_bind.py`). Wer die Form ändert, muss beide anfassen.
