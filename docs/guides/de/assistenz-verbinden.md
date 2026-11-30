# papaia-assist mit Studio verbinden

Für Personen, die papaia Studio und papaia-assist betreiben (Plattform, Identitätsdienst,
Datenschutz). Hintergrund und Entscheidungen: ADR-0072.

## Was das Zusammenspiel leistet

Assistant (papaia-assist, zum Beispiel in Microsoft Teams) kann Studio-Apps für eine Person
**lesend befragen**. Eine App beantwortet nur Fragen, die ihre Verantwortlichen ausdrücklich
bereitgestellt haben („Für Assistant bereitstellen“ in den Einstellungen der App) und die mit einer
Version geprüft wurden. Assistant kann außerdem einen **privaten Entwurf vorbereiten**: Die
Person bekommt einen Link und legt den Entwurf selbst in der Konsole an.

Was gilt:

- Assistant arbeitet immer für eine Person und sieht nie mehr als diese Person in der Konsole.
- In **Direktgesprächen** höchstens bis zur Klasse, die das Regelwerk des Mandanten erlaubt
  (`assistant_max_class`, Vorgabe „intern“, nie höher als „personenbezogen“).
- In **Gruppenräumen bis 100 Mitglieder** gilt der kleinste gemeinsame Nenner: papaia-assist
  schickt die Mitgliederliste signiert mit. Studio prüft die Antwort für jedes Mitglied wie für
  die fragende Person (Sichtbarkeit der App, Regelwerk, Leserechte auf die Zeilen, gebundene
  Merkmale wie die Abteilung). Dürfen alle sie sehen, erscheint sie vollständig. Sonst erscheint
  nur eine **Zusammenfassung**: die Anzahl und höchstens drei unkritische Spalten (höchstens
  „intern“), die die App dafür angegeben hat, dazu ein Link zur App. Die Antwort verrät nie,
  wer das Recht nicht hat; protokolliert werden nur die Zahl der Mitglieder und das Ergebnis.
- **Größere Gruppenräume** und Räume ohne Mitgliederliste bekommen nur öffentliche Daten.
- Geprüft wird die tatsächliche Antwort, nicht nur die angegebene Klasse.
- Jede Frage steht im Audit-Log (Kanal `assistant`, Methode `assistant.query`,
  pseudonym). papaia-assist zählt Aufrufe nur.
- Jede bereitgestellte Frage hat ein eigenes Not-Aus (Ebene „Scope“, `assistant:<Name>`);
  App-, Versions-, Verantwortlichen- und Mandanten-Schalter greifen wie bei der Konsole.

Ohne Einrichtung ist der Kanal aus. Die Adressen unter `/gw/v1/assistant/` antworten dann mit 404.

## 1. Identitätsdienst (Keycloak) einrichten

1. Einen Client `papaia-studio-assist` als **Zielgruppe** anlegen (keine Anmeldung, nur Zielgruppe).
2. Dem Client des Gates von Assistant (`assist-gate`) den **Token-Tausch** (RFC 8693) für diese
   Zielgruppe erlauben.
3. Der getauschte Token muss **genau eine** Zielgruppe tragen (`aud: papaia-studio-assist`), als
   `azp` den Client des Gates, als `sub` die Person und höchstens 300 Sekunden gelten. Tokens mit
   `client_id` (Dienstkonten) lehnt Studio ab, auch wenn sie eine Person nennen.
4. Gruppen, Abteilung und `person_id` wie bei der Anmeldung an der Konsole mitgeben; Studio bildet sie mit
   denselben Einstellungen ab (`PAPAIA_STUDIO_CLAIM_*`).

## 2. Studio-Gateway einrichten

| Variable | Vorgabe | Bedeutung |
|---|---|---|
| `PAPAIA_STUDIO_ASSISTANT_ENABLED` | `false` | Kanal einschalten |
| `PAPAIA_STUDIO_ASSISTANT_ISSUER` | Aussteller der Anmeldung | Aussteller der getauschten Tokens |
| `PAPAIA_STUDIO_ASSISTANT_JWKS_URL` | aus der Discovery | Schlüssel der Tokens |
| `PAPAIA_STUDIO_ASSISTANT_AUDIENCE` | `papaia-studio-assist` | die eine erlaubte Zielgruppe |
| `PAPAIA_STUDIO_ASSISTANT_AUTHORIZED_PARTIES` | `assist-gate` | erlaubte `azp` (Komma-getrennt) |
| `PAPAIA_STUDIO_ASSISTANT_CONTEXT_ISSUER` | – (Pflicht) | `iss` des Kontexts von Assistant |
| `PAPAIA_STUDIO_ASSISTANT_CONTEXT_JWKS_URL` oder `PAPAIA_STUDIO_ASSISTANT_CONTEXT_JWKS` (`_FILE`) | – (eins davon Pflicht) | öffentliche Schlüssel des Kontexts (ES256) |
| `PAPAIA_STUDIO_ASSISTANT_RATE_PER_MINUTE` | `30` | Aufrufe pro Person und Minute |
| `PAPAIA_STUDIO_ASSISTANT_DRAFTS_PER_HOUR` | `5` | vorbereitete Entwürfe pro Person und Stunde |
| `PAPAIA_STUDIO_ASSISTANT_GROUP_RATE_PER_MINUTE` | `10` | Antworten in Gruppenräumen mit Mitgliederliste pro Person und Minute |

Unter dem Sicherheitsprofil `kritis` müssen die Schlüssel- und Aussteller-Adressen `https` sein.

## 3. papaia-assist einrichten

- MCP-Server: `https://<studio>/gw/v1/assistant/mcp` (Streamable HTTP, zustandslos, nur
  JSON-Antworten), Zielgruppe `papaia-studio-assist`.
- Jeder Aufruf trägt den getauschten Token (`Authorization: Bearer`) und den signierten Kontext
  `X-Papaia-Assist-Context`: kompakte JWS mit `typ: papaia-assist-context+jwt`, ES256, `kid`;
  Inhalt `iss`, `aud` (= Studio-Zielgruppe), `sub` (= `sub` des Tokens), `act.sub`
  (`assist:<Kennung>`), `ty_tok` (SHA-256 des Tokens, base64url ohne Auffüllung), `ty_room`
  (`direct` oder `group`; fehlt er, gilt der Raum als Gruppe), `iat`, `exp` (höchstens 60 Sekunden
  später) und eine einmalige `jti`.
- Im Gruppenraum (bis 100 Mitglieder) zusätzlich die signierte Teilnehmerliste
  `X-Papaia-Room-Participants`: kompakte JWS mit demselben Schlüssel wie der Kontext, Kopf genau
  `alg: ES256`, `kid` und `typ: papaia-room-participants+jwt`; Inhalt genau `iss`, `aud`, `qid`
  (Kennung der Frage), `room_id`, `participants` (`sub` aller Mitglieder einschließlich der
  fragenden Person), `iat`, `exp` (höchstens 60 Sekunden später) und `jti`. Jede Liste gilt für
  einen Aufruf; eine Wiederholung lehnt Studio ab. Ohne Liste erhält ein Gruppenraum nur
  öffentliche Inhalte.
- Funktionen: `find_apps` (Format `papaia.find/1`) und je bereitgestellter Frage eine lesende Funktion
  `<kurzname>-<frage>`. `_meta.papaia/contract_digest` ändert sich nur, wenn sich die Frage selbst
  ändert; Assistant kann das als Fingerabdruck festhalten. Jede Antwort nennt ihre Klasse in
  `_meta.papaia/data_class`.
- Entwürfe: `POST https://<studio>/gw/v1/assistant/drafts` mit `{"description": "...", "name":
  "..."}` (gleiche Anmeldung). Die Antwort enthält `link`, `name`, `tier`, `approver`, `reasons`
  und `expires_at`. Den Link nur der Person zeigen, für die er erstellt wurde; er gilt 24 Stunden
  und nur für sie.

## 4. Prüfen, ob es funktioniert

1. Eine App mit einer bereitgestellten Frage prüfen und aktivieren lassen (Prüfung mindestens Stufe T).
2. Im Direktgespräch nach der App fragen: `find_apps` findet sie, die lesende Funktion antwortet.
3. Im Gruppenraum mit bis zu 100 Mitgliedern dieselbe Frage stellen: Darf ein Mitglied die App
   nicht öffnen, wird sie nicht angeboten und die Frage abgelehnt (`forbidden`). Dürfen alle
   Mitglieder die Antwort sehen, erscheint sie vollständig, sonst als Zusammenfassung mit Link.
   In größeren Räumen werden Fragen über „öffentlich“ nicht angeboten und Antworten über
   „öffentlich“ abgelehnt (`room_class`).
4. Im Audit-Log der Verwaltung erscheint der Aufruf mit Kanal `assistant`.
5. Das Not-Aus für die Frage auslösen: Die Funktion verschwindet beim nächsten Aufruf.

## Ablehnungen verstehen

| Code | Bedeutung |
|---|---|
| `token_audience`, `token_party`, `token_issuer`, `token_lifetime`, `service_token` | Token passt nicht zum Vertrag (Abschnitt 1) |
| `context_missing`, `context_signature`, `context_binding`, `context_subject`, `context_replay` | Kontext fehlt, ist falsch signiert, gehört zu einem anderen Token oder wurde wiederverwendet |
| `keys_unavailable` | Schlüssel des Ausstellers nicht erreichbar (503) |
| `room_class` | Antwort wäre für diesen Raum zu sensibel |
| `participants_invalid`, `participants_signature`, `participants_issuer`, `participants_audience`, `participants_expired`, `participants_lifetime`, `participants_replay` | Teilnehmerliste des Gruppenraums fehlerhaft, falsch signiert, abgelaufen oder wiederverwendet |
| `participants_caller` | Die fragende Person fehlt in der Teilnehmerliste (403) |
| `STUDIO-ASSIST-001` | Schreibende Aktion über Assistant: „Diese Aktion ist nur in der App möglich.“ mit Verweis auf die App |
| `unavailable` | Quelle gerade nicht erreichbar; können die Mitglieder des Gruppenraums nicht nachgeschlagen werden, antwortet Studio mit dem JSON-RPC-Fehler `-32603` und rät nicht |
| `rate_limited` | zu viele Aufrufe in kurzer Zeit |
| `forbidden`, `killed`, `not_found` | Recht fehlt (im Gruppenraum: einem Mitglied), App oder Frage abgeschaltet, nicht bereitgestellt |
| `qualification_required` | Für Entwürfe fehlt die Qualifikation für private Apps (Q1) |

Ablehnungen von Token und Kontext erscheinen in der Sicherheitszentrale als Sicherheitsereignis
(`assistant_auth_refused`).
