# Geheimnisse

Diese Dateien werden von `compose.yml` als Docker Secrets nach `/run/secrets/` gemountet.
Nichts davon wird versioniert.

```sh
cd ..
mkdir -p secrets
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out secrets/lti_tool_key.pem
openssl rand -base64 32 > secrets/lti_state_key
openssl rand -base64 32 > secrets/lti_bridge_secret
chmod 600 secrets/lti_tool_key.pem secrets/lti_state_key secrets/lti_bridge_secret
```

- `lti_tool_key.pem` ist der private RS256-Schlüssel des Werkzeugs. Der öffentliche Teil
  erscheint unter `/jwks`; Moodle liest ihn bei der Registrierung.
- `lti_state_key` verschlüsselt den `state`-Parameter des OIDC-Starts.
- `lti_bridge_secret` muss **identisch** im Backend als `LTI_BRIDGE_SECRET` stehen.
  Es verlässt Editor und Browser nie.

Das Schuljahressalz (`LTI_SALT_<jahr>`) steht in `lti.env`, weil der Dienst die Jahreszahl
aus dem Variablennamen liest. Es ist ebenfalls geheim zu behandeln.
