# miniworlds-lti

Brücke von Moodle ins eigene miniworlds-Projekt: **LTI 1.3 prüfen und weiterleiten, sonst nichts.**
Der Dienst gehört zu `miniworlds-editor` und `miniworlds-editor-backend` und speichert **keine Daten**:
keine Datenbank, kein Volume, keine Cookies, keine Dateien. Alles Nötige steckt im Token von Moodle und
in einem `state`-Parameter, der seinen Zustand verschlüsselt selbst mitbringt.

Beschreibung und Plan: `docs/lti.md` im Editor-Repository (Stufe 2).

## Ablauf

```
Moodle ──Launch──► miniworlds-lti ──302──► Editor (#lti=…) ──► Backend (/api/play/lti-bind)
```

- Lernende bekommen eine kurze Zusicherung im URL-Fragment. Der Editor löst sie einmalig beim
  Backend ein und entfernt sie sofort aus der Adresse.
- Ein bekanntes Pseudonym öffnet das vorhandene Projekt; ein neues bekommt eine Kopie der Vorlage
  und einen persönlichen Projektcode.
- Lehrkräfte sehen einen Link zum Lehrerbereich, anonyme Launches den Code-Dialog.
- Der Dienst kennt weder Namen noch E-Mail noch `sub`; das Backend speichert nur einen Hash.

**Voraussetzung im Editor:** Der Editor muss `#lti=` verarbeiten, **bevor** er das zuletzt
benutzte Projekt automatisch öffnet. Sonst kann auf einem geteilten Schulrechner kurz — oder bei
einem Fehler dauerhaft — das lokale Projekt des Vorgängers erscheinen. Diese Änderung liegt im
Editor-Repository (`src/ui/App.tsx`), nicht in diesem Dienst.

## Schnellstart (Entwicklung)

```bash
python -m venv .venv && . .venv/bin/pip install -r requirements.txt
python -c "from app.keys import generate_private_pem; print(generate_private_pem())"   # LTI_TOOL_KEY
python -c "import base64, os; print(base64.b64encode(os.urandom(32)).decode())"        # LTI_STATE_KEY
```

Für einen Start ohne Moodle-Registrierung reicht eine minimale Umgebung:

```bash
export LTI_STATE_KEY="$(python -c 'import base64, os; print(base64.b64encode(os.urandom(32)).decode())')"
export LTI_SALT_2026="$(openssl rand -base64 32)"
uvicorn app.main:create_app --factory --port 8100
```

`LTI_SALT_2026` gilt für das Schuljahr ab 31.07.2026. Ab dem 31.07.2027 muss
`LTI_SALT_2027` gesetzt sein, sonst startet der Dienst nicht.

## Konfiguration

Alles kommt aus der Umgebung. `_FILE`-Varianten lesen den Wert aus einer Datei und haben Vorrang;
das ist für Docker Secrets und mehrzeilige PEM-Schlüssel gedacht.

| Variable | Bedeutung |
|---|---|
| `LTI_BASE_URL` | eigene Adresse, Vorgabe `https://lti.opencoding.de` |
| `EDITOR_URL` | Ziel der Weiterleitung, Vorgabe `https://editor.opencoding.de` |
| `BACKEND_URL` | Lehrerbereich, Vorgabe `https://backend.editor.opencoding.de` |
| `LTI_PLATFORMS` / `LTI_PLATFORMS_FILE` | JSON je `iss`: `client_id`, `auth_login_url`, `jwks_url`, `deployment_ids` |
| `LTI_TOOL_KEY` / `LTI_TOOL_KEY_FILE` | privater RSA-Schlüssel (PEM), `\n` im Env-Wert wird zu einem Zeilenumbruch |
| `LTI_TOOL_KID` | Kennung des Schlüssels, Vorgabe `lti-2026-1` |
| `LTI_STATE_KEY` / `LTI_STATE_KEY_FILE` | 32 Bytes, base64 — verschlüsselt den `state`-Parameter |
| `LTI_SALT_<jahr>` | Salz je Schuljahr; das Schuljahr wechselt am 31.07. |
| `LTI_BRIDGE_SECRET` / `LTI_BRIDGE_SECRET_FILE` | gemeinsamer Schlüssel mit dem Backend (nur diese beiden) |
| `LTI_STATE_TTL_SECONDS` | Vorgabe 300 |
| `LTI_CLOCK_SKEW_SECONDS` | Uhrentoleranz beim Prüfen des Tokens, Vorgabe 60 |
| `LTI_JWKS_TTL_SECONDS` | wie lange die Schlüssel der Plattform im Speicher bleiben, Vorgabe 600 |

`LTI_TOOL_KEY` und `LTI_BRIDGE_SECRET` dürfen fehlen, damit `/health` und `/jwks` schon vor der
Registrierung erreichbar sind. Ohne Schlüssel bleibt `/jwks` leer; ohne Bridging-Secret werden
Moodle-Starts mit einer Fehlerseite abgewiesen.

### `LTI_PLATFORMS`

```json
{
  "https://moodle.example.org": {
    "client_id": "die-von-moodle-vergebene-id",
    "auth_login_url": "https://moodle.example.org/mod/lti/auth.php",
    "jwks_url": "https://moodle.example.org/mod/lti/certs.php",
    "deployment_ids": ["die-deployment-id"]
  }
}
```

`iss` ist die Moodle-Adresse ohne abschließenden Schrägstrich. Die Werte für `auth_login_url`,
`jwks_url`, `client_id` und `deployment_ids` stehen in der Moodle-Werkzeugkonfiguration.

## Docker / Produktion

`compose.yml` geht von Traefik mit dem externen Netz `traefik_default` und dem Cert-Resolver
`alpnresolver` aus. Für eine andere Umgebung die Labels und das Netz anpassen.

### Geheimnisse anlegen

```bash
mkdir -p secrets
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out secrets/lti_tool_key.pem
openssl rand -base64 32 > secrets/lti_state_key
openssl rand -base64 32 > secrets/lti_bridge_secret
chmod 600 secrets/lti_tool_key.pem secrets/lti_state_key secrets/lti_bridge_secret
```

`secrets/lti_bridge_secret` muss **identisch** im Backend als `LTI_BRIDGE_SECRET` stehen.

### Konfiguration

```bash
cp lti.env.example lti.env
chmod 600 lti.env
```

In `lti.env`:

- `LTI_SALT_2026` auf `openssl rand -base64 32` setzen.
- `LTI_PLATFORMS={}` zunächst stehen lassen, damit `/jwks` vor der Registrierung antwortet.
- Nach der Moodle-Registrierung `LTI_PLATFORMS` mit den echten Werten ersetzen und neu starten.

### Starten

```bash
docker compose up -d --build
docker compose logs -f
curl https://lti.opencoding.de/health   # {"ok":true,"stores":"none",...}
curl https://lti.opencoding.de/jwks     # ein RSA-Key mit kid
curl https://lti.opencoding.de/compatibility.json   # Manifest für den Cross-Repo-Check (braucht Backend-Funktion „lti-bind“)
```

Das Image läuft ohne Volume, mit `read_only`, ohne zusätzliche Capabilities und ohne
Uvicorn-Zugriffslog. Damit landen keine IPs, Query-Strings oder `state`-Parameter im Log.

## Moodle registrieren (Systemadmin)

*Site administration → Plugins → Activity modules → External tool → Manage tools → Add tool*,
dann manuell konfigurieren:

| Feld | Wert |
|---|---|
| Tool URL | `https://lti.opencoding.de/lti/launch` |
| LTI version | **1.3** |
| Public key type | RSA key |
| Public keyset URL | `https://lti.opencoding.de/jwks` |
| Initiate login URL | `https://lti.opencoding.de/lti/login` |
| Redirection URI(s) | `https://lti.opencoding.de/lti/launch` |
| Services | **keine** (kein AGS, kein NRPS, kein Tool Settings) |
| Privacy: Name | **nein** |
| Privacy: E-Mail | **nein** |
| Accept grades | **nein** |
| Launch container | **Neues Fenster** |

Die von Moodle vergebene **Client ID** und **Deployment ID** exakt in `LTI_PLATFORMS` übernehmen.
Ohne passende Werte antwortet `/lti/login` mit „unbekannte Plattform“, „Kennung passt nicht“ oder
„unbekannter Einsatz“.

## Aktivität anlegen (Lehrkraft)

1. Im Lehrerbereich ein **Startprojekt** wählen.
2. Einen Code mit **Zugang: Moodle-Link** erzeugen (`access_mode="moodle_link"`), nicht den
   einmaligen Kopiercode. Der Code bleibt wiederverwendbar.
3. In der Moodle-Aktivität als benutzerdefinierten Parameter `link=<CODE>` eintragen.
4. Startcontainer „Neues Fenster“ wählen.

Der Moodle-Link ist **kein Projektcode**: `/api/claim` lehnt ihn ab. Er funktioniert nur zusammen
mit einer gültigen Moodle-Zusicherung. Ein Kind ohne Moodle-Zugang braucht seinen persönlichen
Projektcode, den der erste Start einmalig anzeigt.

## Verhalten und Fehlerfälle

| Fall | Antwort |
|---|---|
| Lernende, gültiger Launch | `302` auf `https://editor.opencoding.de/#lti=…` |
| Lehrkraft | Hinweisseite mit Link zum Lehrerbereich |
| Kein `sub` (anonym) | Hinweis auf den Code-Dialog `?project-code=1` |
| `link` fehlt in der Aktivität | `400` mit Hinweis auf `link=<Projektcode>` |
| `LTI_BRIDGE_SECRET` fehlt | `503` „nicht eingerichtet“ |
| Zusicherung/Code abgelaufen | `401` |
| Moodle-Schlüssel nicht erreichbar | `401` mit `keys_unreachable` |

**Wichtig:** Bei fehlendem `link` oder Secret wird bewusst **nicht** in den normalen Editor
weitergeleitet. Der Editor würde sonst auf einem Schulrechner das zuletzt benutzte Projekt öffnen —
möglicherweise das eines anderen Kindes.

## Betrieb

- **Schuljahressalz:** wechselt am 31.07. Das nächste `LTI_SALT_<jahr>` vorher setzen. Neues Salz
  bedeutet neue Pseudonyme und damit neue Projekte; alte Projekte bleiben über den persönlichen
  Code erreichbar.
- **Bridging-Secret:** nur im LTI-Dienst und im Backend. Rotation außerhalb des Unterrichts;
  laufende Zusicherungen (60 s) schlagen kurz fehl.
- **NTP:** `state` und Zusicherung haben kurze Fristen, die Uhren müssen synchron sein. Die Toleranz
  beim Prüfen des Tokens ist bewusst klein (`LTI_CLOCK_SKEW_SECONDS`, Vorgabe 60), damit ein
  abgelaufenes Token nicht minutenlang weiter gilt.
- **Replay:** Der Dienst merkt sich keinen `state`, also lässt sich ein abgefangenes Paar aus
  `id_token` und `state` bis zum Ablauf des `state` ein zweites Mal einlösen
  (`LTI_STATE_TTL_SECONDS`, Vorgabe 300, plus Uhrentoleranz). Das Paar überträgt sich nur im
  POST-Rumpf von Moodle, steht in keinem Log und ist an Kurs und Pseudonym gebunden — wer es
  abfängt, kommt an genau dieses eine Projekt. Ein kleineres `LTI_STATE_TTL_SECONDS` verkleinert
  das Fenster auf Kosten der Zeit, die eine Anmeldung in Moodle dauern darf.
- **Backups:** Der Dienst hat nichts zu sichern. Zu sichern sind Tool-Key, State-Key,
  Bridging-Secret, Salz und die Backend-Daten.
- **Logs:** Der Dienst loggt nur Fehlerklasse und `iss`, keine Namen, E-Mails oder `sub`.
  Uvicorn-Zugriffslogs sind im Image abgeschaltet. `compose.yml` begrenzt die Docker-Logs auf
  3 × 10 MB.
- **nginx:** Der LTI-Vhost sollte `access_log off;` setzen. Sonst protokolliert der Host IP,
  User-Agent und die Request-URL von `/lti/login` — dort stehen `login_hint` und der
  verschlüsselte `state`. Der Dienst selbst sieht diese Logs nicht.

## Prüfen

```bash
.venv/bin/python -m pytest -q
```

Mitgeprüft wird unter anderem:

- nach Gesundheitsprüfung, Login und Launch entsteht **keine Datei**;
- der Lernenden-Launch ist ein `302` mit Zusicherung im Fragment;
- der Launch prüft gegen die Schlüssel der **Plattform**, auch wenn `LTI_TOOL_KEY` gesetzt ist;
- eine Lehrkraft bekommt den Weg in den Lehrerbereich, keine Zusicherung;
- ein fehlender `link` führt zu einer Fehlerseite, nicht in den Editor;
- ein fehlendes Bridging-Secret führt zu `503`;
- ein fehlendes Schuljahressalz verhindert den Start und im Betrieb eine Fehlerseite statt `500`;
- ein gerade abgelaufenes Token wird abgelehnt (kleine Uhrentoleranz);
- Schlüssel, State-Key und Secret lassen sich aus Dateien lesen;
- Plattformen lassen sich aus einer JSON-Datei lesen.

## Stand

Schritt A bis D des Plans sind umgesetzt: Gerüst, Launch-Prüfer, verschlüsselter `state`, Abruf der
Plattform-Schlüssel, Zusicherung für das Backend, Editor-Annahme und `/api/play/lti-bind`. Dazu
kommen jetzt Dockerfile, Compose, Secret-Dateien und CI. Offen ist Schritt E: die Registrierung im
echten Moodle und ein Probelauf mit einer Klasse.

Das Format der Zusicherung ist durch zwei Prüfungen festgehalten: einen **goldenen Wert** hier und
dessen Prüfung im Backend (`tests/test_lti_bind.py`). Wer die Form ändert, muss beide anfassen.
