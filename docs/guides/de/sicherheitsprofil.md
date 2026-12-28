# Sicherheitsprofil `kritis`

Für Betreiber kritischer Infrastruktur gibt es das Sicherheitsprofil `kritis`
([ADR-0068](../../adr/0068-security-profile-kritis.md)). Es wird plattformweit gesetzt:

```
PAPAIA_SECURITY_PROFILE=kritis
```

papaia Studio übernimmt den Wert. Ein eigener Wert (`PAPAIA_STUDIO_SECURITY_PROFILE`, in der
Steuerungsebene `PAPAIA_STUDIO_CP_SECURITY_PROFILE`) darf nur strenger sein als die Plattform,
nie schwächer. Im Helm-Chart heißt der Schalter `global.securityProfile`.

## Was passiert

Unter `kritis` prüft jeder Dienst beim Start seine Einstellungen. Schwächt eine Einstellung die
Sicherheit, startet der Dienst nicht. Die Fehlermeldung nennt **alle** betroffenen Einstellungen
auf einmal, mit Begründung. Die vollständige Liste steht in ADR-0068. Die wichtigsten Punkte:

* Jede Verbindung nach außen und zwischen den Diensten verwendet `https`.
* Gateway und App-Host melden sich bei der Steuerungsebene mit Client-Zertifikat an, nicht mit
  einem gemeinsamen Geheimnis (`PAPAIA_STUDIO_CP_INTERNAL_AUTH_MODE=mtls`, hinter einem
  TLS-Proxy `mtls_header`).
* Datenbank-URLs verlangen TLS mit geprüftem Servernamen: `sslmode=verify-full` (Gateway) bzw.
  `ssl=verify-full` (Steuerungsebene). Fehlt der Parameter oder steht dort `require` oder
  `verify-ca`, startet der Dienst nicht.
* Sicherheitsereignisse gehen nur über `tcp+tls://` an das SIEM, Redis nur über `rediss://`.
* Zu den Modellen spricht das Gateway mindestens TLS 1.3. Eine eigene CA und ein
  Client-Zertifikat setzen Sie mit `PAPAIA_STUDIO_LLM_TLS_CA_FILE`,
  `PAPAIA_STUDIO_LLM_TLS_CLIENT_CERT` und `PAPAIA_STUDIO_LLM_TLS_CLIENT_KEY`.
* Der App-Host verlangt Fetch-Metadaten und Trusted Types in jeder CSP-Vorlage.

Auch im Katalog lehnt die Steuerungsebene unter `kritis` ab (Antwort `422`,
`security_profile_kritis`):

* Anbindungen mit `legacy_passthrough` oder `context_assertion: off`,
* Anbindungen, Datenquellen und Modell-Backends ohne `https`.

Bestehende Einträge bleiben unverändert. Prüfen Sie den Katalog daher **vor** dem Umstellen.

## Interne Zertifikate (Suite-PKI)

papaia Studio stellt selbst keine Zertifikate aus. Die interne Zertifizierungsstelle (CA) ist ein
eigener Bestandteil der papaia-Plattform, die **Suite-PKI**. Sie dient allen Modulen (Studio, Flow,
Assistant, Data) und legt die Zertifikate in einem festen Verzeichnis ab
([Vertrag](../../contracts/platform-pki.md), [ADR-0073](../../adr/0073-internal-tls-from-the-suite-pki.md)).

**So funktioniert es**

* Studio meldet in `papaia-app.yaml` (`pki:`) an, welche Zertifikate es braucht: Server-Zertifikate
  für Gateway, Steuerungsebene und Datenbank, Client-Zertifikate für Gateway und App-Host.
* Die Suite-PKI schreibt sie nach `<PAPAIA_PKI_DIR>/papaia-studio/<dienst>/`: `ca.crt`
  (vertrauenswürdige CAs), `tls.crt`/`tls.key` (Server), `client.crt`/`client.key` (Client).
  Schlüssel haben die Rechte `0400` und gehören dem Benutzer des jeweiligen Dienstes.
* Jeder Dienst sieht nur sein eigenes Verzeichnis, schreibgeschützt. Der Schlüssel der CA liegt nie
  in diesem Verzeichnis und nie in einem laufenden Container.
* Ist `PAPAIA_PKI_DIR` gesetzt (das übernimmt der papaia-Kern, sobald die Suite-PKI aktiv ist),
  schaltet das Add-on alle internen Verbindungen auf TLS 1.3 um: Gateway und App-Host zur
  Steuerungsebene mit Client-Zertifikat, Steuerungsebene zum Gateway (Schlüssel der Anmeldung über
  Port 8081), beide zur Datenbank mit `verify-full`. Die Datenbank nimmt dann nur noch
  TLS-Verbindungen an. Weitere Einstellungen sind nicht nötig.
* Ohne `PAPAIA_PKI_DIR` und im Profil `standard` bleibt alles wie bisher.
* Die öffentlichen Zertifikate der Shell- und App-Adressen (z. B. von einer öffentlichen CA oder
  das Origin-Zertifikat eines vorgeschalteten Edge-Dienstes) bleiben am Reverse-Proxy. Die
  interne CA gilt nur für Verbindungen zwischen den Diensten. Beides besteht nebeneinander.

**Erneuern (Rotation)**

* Zertifikate der Dienste gelten höchstens 90 Tage. Die Suite-PKI erneuert sie nach zwei Dritteln
  der Laufzeit, tauscht die Dateien aus und startet das Add-on neu. Die Dienste lesen die
  Zertifikate nur beim Start.
* Von Hand, nachdem Sie Dateien selbst ersetzt haben: `papaia-ctl addon stop papaia-studio`, dann `papaia-ctl addon start papaia-studio`
  (Helm: `kubectl rollout restart` der Deployments).
* Ein erneuertes Zertifikat eines Dienstes stört die anderen nicht: Die Steuerungsebene prüft CA
  und Namen (CN), keine Fingerabdrücke.
* Ablaufdaten prüfen: `openssl x509 -noout -enddate -in <datei>`.

**Eigene CA oder eigene Zertifikate**

* *Unternehmens-CA:* Die Suite-PKI signiert mit einer Zwischen-CA Ihrer Unternehmens-PKI.
  `ca.crt` enthält dann Wurzel- und Zwischen-CA.
* *Anderswo ausgestellte Zertifikate:* Legen Sie die Dateien mit denselben Namen, Eigentümern
  (Benutzer-ID aus `pki:`, Datenbank `70`) und Rechten ab und starten Sie das Add-on neu. Das
  Server-Zertifikat braucht den Dienstnamen als DNS-Namen (SAN), das Client-Zertifikat den
  Dienstnamen als CN und den Verwendungszweck `clientAuth`.
* Im Helm-Chart: `internalTls.enabled=true` und je Dienst ein Secret mit denselben Dateien
  (`internalTls.secrets.gateway`, `.controlPlane`, `.appHost`).

Zum Ausprobieren erzeugt `scripts/dev-pki.sh` einen Wegwerf-Satz im selben Aufbau. Das Skript ist
**nicht für den Betrieb** gedacht.

## Umstellen

1. Suite-PKI aktivieren (oder die Zertifikatsdateien selbst ablegen) und `PAPAIA_PKI_DIR` setzen,
   siehe oben.
2. Redis- und SIEM-Verbindungen auf TLS umstellen; eigene Datenbank-URLs (Helm) um
   `verify-full` ergänzen.
3. Anbindungen mit `legacy_passthrough` auf `gateway_sts` oder `token_exchange` umstellen.
4. `PAPAIA_SECURITY_PROFILE=kritis` setzen und die Dienste neu starten.
5. Startet ein Dienst nicht, nennt sein Log jede Einstellung, die noch zu ändern ist.

`standard` ändert am bisherigen Verhalten nichts.
