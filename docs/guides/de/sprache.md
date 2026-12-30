# Spracheingabe einrichten

*English version: [../voice.md](../voice.md).*

Für die Verwaltung. Die Spracheingabe ist **aus**, bis Sie ein Modell zur Spracherkennung
einrichten. Apps mit Sprache funktionieren auch ohne: Man tippt die Befehle, und die App sagt, dass
die Spracherkennung nicht eingerichtet ist. Die Entscheidung dahinter steht in
[ADR-0090](../../adr/0090-voice-commands-and-dictation.md).

## Wohin die Aufnahme geht

```
Person drückt die Schaltfläche ─► Fenster der Plattform nimmt auf (höchstens 60 s) ─► Gateway ─► Modell ─► Text ─► App
```

- **Die Aufnahme geht vollständig an das Backend, das Sie einrichten.** Betreiben Sie es selbst,
  bleibt sie bei Ihnen. Betreibt es ein Anbieter, gehen gesprochene Worte, Stimme und
  Hintergrundgeräusche an diesen Anbieter.
- papaia Studio speichert die Aufnahme nicht und schreibt weder Aufnahme noch Text in ein Log. Im
  Entscheidungslog steht unter einem Pseudonym, dass Spracheingabe genutzt wurde.
- **Was das Backend protokolliert oder aufbewahrt, kann papaia Studio nicht steuern.** Prüfen Sie das
  vor dem Einschalten; viele Server haben ein Debug-Log oder eine Ablage für empfangene Dateien.
- Die App erhält nur den Text. Wer spricht, wird nicht erkannt.

## Was Sie brauchen

1. **Ein Modell zur Spracherkennung** hinter einer Adresse, die `POST
   {base_url}/audio/transcriptions` beantwortet (Multipart-Upload mit den Feldern `file`, `model`,
   `language` und `response_format=json`, Antwort `{"text": "..."}`) und Aufnahmen als WebM, Ogg
   und MP4 annimmt, wie Browser sie erzeugen. Viele Modell-Gateways und Server zur Spracherkennung
   bieten das. papaia Studio bringt kein solches Modell mit.
2. **Einen Eintrag im Modellkatalog** (*Verwaltung → Datenkatalog → Modelle*) wie für jedes andere
   Modell: Adresse, Standort (`local`, `eu`, `third_country`), höchste Datenklasse,
   Auftragsverarbeitung. Jemand aus der Verwaltung stimmt zu, bei eingeschaltetem
   Vier-Augen-Prinzip eine zweite Person. Geben Sie dem Modell einen eigenen Alias, zum Beispiel `speech`. Sobald die Einstellung unten gilt, schickt *Testen* in dieser Liste dem
   Modell einen Ton und sagt, ob es Aufnahmen annimmt.
3. **Die Einstellung** `PAPAIA_STUDIO_SPEECH_MODEL` des Gateways mit diesem Alias (Compose und
   papaia-Add-on: in der `.env`; Helm: `speech.model`), danach den Container des Gateways neu
   anlegen, damit er die Einstellung liest (Compose: `docker compose up -d`).
4. **Innerhalb der papaia-Plattform:** Der Plattformkatalog muss das Modell mit seiner höchsten
   Datenklasse nennen, wie bei jedem anderen Modell. Ein Modell, das dort fehlt, wird abgelehnt.
5. **HTTPS** unter der Adresse der Konsole. Ohne HTTPS geben Browser kein Mikrofon frei.
6. **Ein eigener Reverse-Proxy** vor der Konsole darf keine eigene `Permissions-Policy` senden, die
   das Mikrofon verbietet, und muss Aufnahmen durchlassen (eine Minute aus dem Browser hat etwa 300
   kB).

| Einstellung des Gateways | Helm | Vorgabe | Bedeutung |
|---|---|---|---|
| `PAPAIA_STUDIO_SPEECH_MODEL` | `speech.model` | leer (aus) | Alias aus dem Modellkatalog |
| `PAPAIA_STUDIO_SPEECH_MAX_BYTES` | `speech.maxBytes` | `1048576` (1 MiB) | Größte Aufnahme, 64 KiB bis 10 MiB |
| `PAPAIA_STUDIO_SPEECH_TIMEOUT` | `speech.timeoutSeconds` | `60` | Längste Wartezeit auf den Text in Sekunden, höchstens 300 |

Adresse, Schlüssel, TLS, erlaubte Ziele nach außen, Gruppen, die den Alias nutzen dürfen, und
Token-Budgets wirken wie bei jedem anderen Modell; meldet ein Backend keinen Verbrauch, werden
50 Token je Sekunde Sprache gebucht. Im Sicherheitsprofil `kritis` braucht das Backend `https`. Alle
Einstellungen: [configuration.md](../../operations/configuration.md) (englisch).

Die höchste Datenklasse des Backends entscheidet, welche Apps es nutzen können. Eine App, deren
Sprachteil `personal` ist oder die schon personenbezogene Daten gelesen hat, braucht ein Modell, das
für `personal` freigegeben ist. Sonst wird die Aufnahme abgelehnt und nicht an ein schwächeres
Backend geschickt.

## Vermerke per Sprache

Mit der Vorlage **Vermerke per Sprache** diktieren Menschen auf der Baustelle einen Vermerk und ordnen ihn einem Kunden
und einer Baustelle aus einer Liste zu; wie die Listen eingerichtet werden, steht in
[dokumente.md](dokumente.md#werte-mit-einer-liste-abgleichen). Ihre Vermerke und ihr Sprachabschnitt haben die Klasse
`personal`, daher muss die Spracherkennung für diese Klasse freigeschaltet sein.

## Vor dem Einschalten

- [ ] Backend geprüft: wer es betreibt, wo, was es protokolliert und aufbewahrt,
      Auftragsverarbeitungsvertrag.
- [ ] Verzeichnis der Verarbeitungstätigkeiten ergänzt
      ([Vorlage](../../compliance/records-of-processing-template.md#voice-input), englisch),
      Bedarf einer Datenschutz-Folgenabschätzung geprüft
      ([Leitfaden](../../compliance/gdpr.md#voice-input), englisch).
- [ ] Betriebsrat oder Personalrat beteiligt
      ([Leitfaden](../../compliance/works-council.md#voice-input), englisch).
- [ ] Beschäftigte informiert: wohin die Stimme geht, dass Tippen immer möglich ist, dass andere
      nicht mit aufgenommen werden dürfen.
- [ ] Regeln für Räume, in denen andere zu hören sind.

## Am gemeinsamen Terminal

Sprache geht an einem Kiosk-Gerät in den Apps dieses Geräts. Solange jemand aufnimmt oder die
Aufnahme erkannt wird, bleibt die Person angemeldet. „Person wechseln“ und das Ende der Ruhezeit
beenden beides; ein Text, der danach noch ankommt, wird verworfen und erreicht nie die nächste
Person (ADR-0115).

## Ausschalten

- **Ganz:** Einstellung leeren und den Container des Gateways neu anlegen. Die Apps behalten das
  Textfeld.
- **Sofort:** Not-Aus für die App oder für die Berechtigung `media:speech`. Der Not-Halt der
  Plattform hält die Spracherkennung zusammen mit allen Modellaufrufen an.

## Wenn es nicht funktioniert

| Was man sieht | Ursache |
|---|---|
| Apps mit Sprache zeigen keine Schaltfläche **Sprechen** | Die Einstellung ist leer |
| „Die Spracherkennung ist hier nicht eingerichtet“ nach einer Aufnahme; die Schaltfläche verschwindet dann | Die Einstellung nennt einen Alias, der nicht im Katalog steht |
| „Zu viele Anfragen“, während mehrere aufnehmen | Das Backend ist langsam: Höchstens zwei Aufnahmen je Sitzung und, mit der voreingestellten Größe, 32 je Gateway-Prozess warten gleichzeitig darauf |
| „Der Mikrofonzugriff wurde nicht erlaubt“, oder der Browser fragt nicht | Seite nicht über HTTPS geöffnet, Mikrofon im Browser oder durch Vorgaben der Organisation gesperrt, oder ein Proxy verbietet es |
| Ablehnung wegen der Datenklasse | Kein Backend mit diesem Alias ist für die Klasse der App und der gelesenen Daten freigegeben |
| „Die Aufnahme konnte nicht in Text umgewandelt werden“ | Das Backend antwortet nicht rechtzeitig, kennt Adresse oder Modell nicht oder kann das Format nicht lesen |
| Falsche Wörter | Sprache der App, Hintergrundgeräusche oder das Modell selbst. Wählen Sie Formulierungen, die deutlich verschieden klingen |
| Nichts wird vorgelesen | Der Befehl war getippt (getippte Befehle beantwortet die App nur schriftlich), oder auf dem Gerät ist keine Stimme für diese Sprache installiert. papaia Studio nutzt dafür keinen Dienst im Internet |
