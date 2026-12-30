# Anbindungen der Plattform

Für Personen in der Verwaltung von papaia Studio (Verbindungen, Plattform, Datenverantwortung).

## Was „Anbindungen“ zeigt

Unter **Verwaltung → Anbindungen** steht alles, was die papaia-Plattform anderen Modulen anbietet:
Dokumente, Wissenssuche, Abläufe und jedes weitere Add-on. Die Liste kommt aus dem
Plattformkatalog, den der papaia-Kern schreibt. Niemand muss dafür eine Datei anlegen: Ein neu
installiertes Add-on erscheint binnen einer Minute, ohne Neustart von Studio. Läuft Studio ohne
papaia-Plattform, bleibt die Liste leer.

Je Anbindung zeigt die Liste Name, Anbieter mit Version, Art (zum Beispiel MCP-Server) und jede
Funktion mit ihrer Wirkung (liest, schreibt, löscht, sendet, prüft) und ihrer Datenklasse.

Ein Angebot erlaubt noch nichts. Keine App erreicht eine Anbindung, nur weil sie hier steht.

## Aus einer Anbindung eine Verbindung anlegen

1. **Verbinden** wählen. Name der Verbindung und Datenverantwortung prüfen
   (`group:<Gruppe>` oder `person:<Kennung>`). Die Datenverantwortung tragen Sie selbst ein.
2. **Vorschlag anlegen.** Die Verbindung entsteht als Vorschlag und ist ausgeschaltet.
3. **Zwei Zustimmungen.** Jemand aus der Verwaltung (Plattformverwaltung oder Rolle
   Datenverantwortung) und die genannte Datenverantwortung stimmen unter
   **Änderungen** zu. Ist das Vier-Augen-Prinzip der Plattform an, müssen das zwei verschiedene
   Personen sein, und keine davon hat den Vorschlag angelegt. Ist es aus, darf die Person, die
   den Vorschlag angelegt hat, zustimmen und, wenn sie beide Rollen hat, beide Zustimmungen auf
   einmal geben; das Audit-Log kennzeichnet das als Selbstfreigabe. Die Liste zeigt, welche
   Zustimmung noch fehlt. Lehnt eine der beiden ab, ist der Vorschlag erledigt.
4. **Funktionen festschreiben.** Danach werden die Funktionen mit ihren Datenklassen
   festgeschrieben, wie bei jeder Verbindung. Die Angaben aus dem Katalog sind dafür nur ein Hinweis.

Verbinden lassen sich laufende MCP-Server, die mit dem Token der Person arbeiten. Andere Einträge
(Schnittstellen, Oberflächen, gestoppte Add-ons) zeigt die Liste mit „Nicht verbindbar“ und dem
Grund auf Englisch.

## Wer liest: immer die Person, die die App gerade nutzt

Eine App liest aus einer Anbindung immer mit den Rechten der Person, die sie gerade nutzt. Das
gilt auch für geteilte Apps: Öffnet Ben eine App, die Anna gebaut und mit ihm geteilt hat, sieht
er nur, was er in der Quelle selbst sehen darf, nie Annas Dokumente.

- Jeder Aufruf geht mit einem Token der Person an die Quelle, getauscht im Anmeldedienst der
  Plattform: genau eine Zielgruppe (die der Quelle), höchstens 300 Sekunden gültig. Stellt der
  Anmeldedienst längere Tokens aus, verweigert Studio den Aufruf (Meldung „nicht verfügbar“).
- Die Art der Anmeldung einer Verbindung aus dem Plattformkatalog lässt sich nicht ändern. Ein
  Versuch, sie auf ein Gateway-Token oder das Durchreichen umzustellen, wird mit
  `platform_connection_needs_exchange` abgelehnt.
- Studio speichert keine Antworten der Quellen. Getauschte Tokens behält Studio höchstens
  60 Sekunden, je Anmeldung und Person; beim Abmelden sind sie sofort weg.
- Passt das Token einer Anmeldung nicht zur angemeldeten Person, liest Studio nichts und bittet um
  eine neue Anmeldung (Sicherheitsereignis `person_token_mismatch`).

## Schreiben aus Apps: nur nach Bestätigung

Apps dürfen in eine Anbindung schreiben, auch ohne Code (eine Schaltfläche in einer Tabelle).
Geschrieben wird immer als die Person, die die App nutzt; die Quelle entscheidet selbst über
ihre Rechte.

- **Freischaltung je Funktion.** Eine Funktion ist für Apps nur so weit freigeschaltet, wie sie
  angeheftet ist: lesend (Vorgabe), schreibend oder löschend. Eine schreibende Funktion, die
  nur lesend angeheftet ist, bietet der Baukasten nicht an und das Gateway ruft sie nicht auf
  (`write_not_enabled`). Löschende Funktionen sind damit gesperrt, bis Sie sie ausdrücklich
  löschend anheften.
- **Bestätigung.** Vor jedem Schreiben zeigt die Plattform (nicht die App) einen Dialog mit
  Anbindung, Funktion und betroffenem Objekt. Ohne „Ausführen“ wird nichts gesendet. Nach dem
  Schreiben erscheint „Ausgeführt am <Zeit>. Kennung: <Kennung>“; die Kennung finden Sie im
  Audit-Log.
- **Angaben je Funktion** (`write_actions` der Anbindung): Anzeigename, das Argument, das das
  Objekt nennt, eine Gegenoperation für „Rückgängig“ (15 Sekunden, mit denselben Argumenten)
  und wer außer der Person betroffen ist. Bei Anbindungen aus dem Plattformkatalog kommen
  Anzeigename und Objekt aus dem Katalog; Gegenoperation und Betroffene tragen Sie nach. Eine
  Änderung dieser Angaben braucht eine Freigabe, bei eingeschaltetem Vier-Augen-Prinzip durch eine
  zweite Person.
- **Ablehnung durch die Quelle.** Darf die Person das nicht, lehnt die Quelle ab, und die App
  zeigt „Dafür fehlt Ihnen das Recht in <Anbindung>.“ (`STUDIO-RIGHT-001`). Die Quelle bleibt
  unverändert.
- **Neue Schreibaktion in einer freigegebenen App** gilt als Berechtigungsänderung und braucht
  eine neue Prüfung; bis dahin läuft die bisherige Version.

### Audit-Log jeder Schreibaktion

Jedes Schreiben, Senden und Löschen aus einer App und jeder abgelehnte Zugriff auf eine
Anbindung erzeugt genau einen Eintrag im Audit-Log der Plattform (`papaia.audit/1`): wer (Kennung der
Person), welche Anbindung und Funktion, mit welchem Ergebnis (erlaubt, abgelehnt, Fehler). Nie
enthalten sind Anmeldedaten, Inhalte oder Werte der Argumente. Studio gibt jedem Vorgang eine
Vorgangskennung (`X-Papaia-Correlation-Id`) mit bis zur Quelle; die Quelle schreibt ihren eigenen
Eintrag mit derselben Kennung, so lassen sich beide Einträge zusammenführen.

Gelesen wird das Audit-Log nur in `papaia-audit` (Manager, Seite „Audit-Log“ mit der Rolle
`papaia-auditor`), nicht in Studio. Im papaia-Betrieb blendet Studio seine eigene Seite
„Audit-Log“ aus und beantwortet deren Abfragen nicht; die eigene Kette in Studio wird weiter
geschrieben und dient nur Abgleich und Wiederherstellung. Die Einträge warten in der Datenbank
des Gateways, bis `papaia-audit` sie bestätigt; ist `papaia-audit` nicht erreichbar, läuft Studio
weiter.

In den Entscheidungen der Sicherheitszentrale nach einer bestimmten Person suchen darf im
papaia-Betrieb nur, wer die Rolle `papaia-auditor` hat. Alle anderen sehen das Feld „Person“
nicht; eine solche Abfrage über die Schnittstelle lehnt Studio ab (`STUDIO-AUDIT-001`). Ohne
Personenfilter bleiben die Entscheidungen lesbar; es zeigt nur Pseudonyme.

## Wenn eine Anbindung verschwindet

Wird ein Add-on entfernt, steht die Anbindung binnen einer Minute als **Nicht mehr vorhanden** in
der Liste; der Vorgang steht in der Spur. Alle
Verbindungen, die daraus entstanden sind, werden sofort gesperrt; Apps erhalten die Meldung „Die
Datenquelle ist nicht mehr da“. Nichts wird gelöscht. Kommt die Quelle zurück, funktionieren die
Verbindungen wieder. Die Verwaltung der Verbindungen erhält eine Benachrichtigung.

## Not-Aus für eine Anbindung

Unter **Not-Aus** gibt es die Ebene **Plattformquelle**. Geben Sie den Namen der Erweiterung ein und
wählen Sie das Ziel: Der Name der Erweiterung allein (`platform:<Erweiterung>`) stoppt alles, was aus ihr
verbunden ist, der Name mit Dienst (`platform:<Erweiterung>/<Kennung>`) nur diesen einen Dienst.
Die Vorschau zeigt vorher, welche Apps betroffen sind.

Sperren wirkt sofort und braucht keine zweite Person. Aufrufe an die gesperrte Anbindung werden mit
`STUDIO-SOURCE-004` abgelehnt; andere Anbindungen und die Tabellen der App laufen weiter. Aufheben
braucht zwei Schritte: Eine Person beantragt es mit Begründung, dann stimmt jemand mit derselben
Rolle zu. Ist das Vier-Augen-Prinzip an, muss das eine andere Person sein. Bis dahin bleibt die Sperre aktiv.

## Not-Halt der Plattform

Hält die Plattform mit `papaia-ctl halt set` an, lehnt Studio Speichern, Senden, Löschen,
Modellanfragen und das Starten von Abläufen ab (`STUDIO-HALT-002`). Das gilt auch für den
Baukasten: Vorschläge übernehmen und Entwürfe für Assistant vorbereiten. Lesen bleibt möglich.
Jede Seite der Konsole für angemeldete Personen zeigt den festen Hinweis „Die Plattform ist durch
einen Not-Halt angehalten.“, auch eine laufende App, ein Ablaufschritt und der Kiosk.
Benachrichtigungen bleiben in der Warteschlange und gehen nach dem Aufheben einmal hinaus. Studio
liest dazu den Ordner `state/` der Plattform schreibgeschützt; einzurichten ist nichts.

## Modelle: Grenze aus dem Plattformkatalog

Welche Schutzstufe ein Modell höchstens erhalten darf, legt die Plattform fest: Der
Plattformkatalog (`platform/services.json`, Abschnitt `models`) nennt sie je Modell. Ohne
Entscheidung des Betriebs ist das `internal`. Studio liest den Katalog spätestens alle 30
Sekunden. Eine gesenkte Stufe gilt damit nach höchstens 30 Sekunden, ohne Neustart.

Die Einstellung in Studio kann die Stufe nur senken, nie anheben. Es gilt die niedrigere der
beiden Stufen. Steht unter **Verwaltung > Datenkatalog > Modelle** eine höhere Stufe als
im Katalog, nimmt Studio die Einstellung an und zeigt darunter „Von der Plattform begrenzt auf“ mit
der Stufe aus dem Katalog.

Kann Studio die Stufe nicht sicher lesen, ist das Modell gesperrt: Der Katalog fehlt oder ist
ungültig, der Abschnitt `models` fehlt oder ist leer, das Modell steht nicht darin, oder die Stufe
fehlt oder ist kein Name der Skala (Groß- und Kleinschreibung zählt). Dann lehnt Studio jeden
Aufruf dieses Modells ab, auch mit öffentlichen Daten, und zeigt „Gesperrt: Die Plattform nennt für
dieses Modell keine Schutzstufe.“ Jede Ablehnung wegen der Schutzstufe schreibt eine Zeile ins
Audit-Log der Plattform (`papaia.audit/1`): Modell, Stufe der Anfrage und im Fehlercode
`class_policy.<Stufe im Katalog>.<Stufe in Studio>` (`none` für ein gesperrtes Modell). Inhalte
stehen nie darin.

Auch die Stufe in Studio selbst muss genau ein Name der Skala sein. Fehlt sie oder ist sie
unbekannt, leer oder anders geschrieben (`Confidential` statt `confidential`), ist das Modell
gesperrt, auch ohne Plattformkatalog. Beim Anlegen, im Seed und bei `papaia-studio admin apply`
wird ein solcher Wert abgelehnt; eine ältere gespeicherte Einstellung mit einem solchen Wert
zeigt das Modell als gesperrt. Im Fehlercode der Audit-Zeile steht dann `unknown` als Stufe in
Studio.

Ohne Plattformkatalog (Studio allein betrieben) gilt die Einstellung in Studio.

### Zweite Prüfung am Modell-Gateway

Jede Anfrage an ein Modell nennt dem Modell-Gateway der Plattform ihre Schutzstufe: bei einer
App die Stufe der Daten, die die App in diesem Aufruf gelesen hat, bei der Bauhilfe
`internal`. Die App kann diese Stufe nicht setzen. Liegt sie über der Stufe des Modells, lehnt
das Gateway ab, bevor ein Modell die Anfrage sieht. Studio zeigt das wie die eigene Ablehnung
wegen der Schutzstufe. Eine ungültige Stufe meldet Studio als ungültige Anfrage, eine dem Gateway
unbekannte Stufe des Modells als „nicht verfügbar“. Jede dieser Ablehnungen schreibt eine Zeile
ins Audit-Log mit dem Code des Gateways (`class_exceeded`, `invalid_data_class` oder
`route_class_unknown`) als Fehlercode.

### Modell zum Auslesen von Dokumenten

Apps können fotografierte Dokumente und PDFs auslesen lassen, sobald ein Backend im Modellkatalog mit
`images: true` gekennzeichnet ist. **Ab dann gehen die Seiten mit allem, was darauf steht, an dieses
Backend.** Einrichten und ein Modell messen: [dokumente.md](dokumente.md).

### Modell zur Spracherkennung

Auch das Modell, das gesprochene Worte in Text umwandelt, steht in diesem Katalog und unterliegt
denselben Grenzen. Einrichten: [sprache.md](sprache.md).

## Speicherplatz je App

**Verwaltung > Einstellungen > Kontingente** zeigt neben den monatlichen Modellbudgets, wie viel jede
App aufbewahrt: **Gespeicherte Einträge** sowie **Fotos und Dateien**, jeweils gegen die geltende
Grenze ([ADR-0118](../../adr/0118-storage-budgets-per-app.md), Englisch). Jede App darf 1.000.000
Einträge und 1 GB Fotos und Dateien aufbewahren, sofern Sie keinen anderen Standard (**Jede App
(Standard)**) oder eine Grenze für eine App festlegen. Ein leeres Feld kehrt zum Standard zurück. Eine
volle App nimmt keine neuen Einträge oder Dateien an; die Personen sehen, dass der Speicherplatz der
App erreicht ist, und nichts wird halb gespeichert. Eine gesenkte Grenze löscht nichts. Die Zahlen
kommen mit dem Nutzungsbericht des Gateways (standardmäßig alle 15 Minuten); die Grenzen gelten
innerhalb einer Minute.

## Mein Bereich und Datenschutzanfragen

- **Mail-Erinnerung des Betriebsrats.** „Mein Bereich“ bietet diese Einstellungen nur an, solange die
  Erinnerung für die Installation eingeschaltet ist. Schalten Sie sie aus, bleibt die Wahl der Personen
  gespeichert und steht weiter in ihrem Datenexport.
- **Gestartete Abläufe.** Studio merkt sich 90 Tage lang, welche Abläufe eine Person aus Apps gestartet
  hat, damit Apps zeigen können, was aus einem Antrag wurde. Die Person sieht, exportiert und löscht
  diese Liste in „Mein Bereich“. Das Löschen beendet keinen Ablauf in Flow. Es hat einen Beleg und
  wird nach einer Wiederherstellung mit dem Löschjournal erneut angewendet.
- **Berichtigungen** (Art. 16 DSGVO) erreichen die Datenschutzkoordination als Aufgabe. Ist das
  Vier-Augen-Prinzip an, vergeben Sie diese Rolle an mindestens zwei Personen, denn niemand schließt dann
  den eigenen Antrag.
- **Anfragen, einen Ablauf für Apps freizuschalten**, stehen in der Aufgabenliste der
  Plattformverwaltung und öffnen die Verwaltung der Ziele im Datenkatalog. Die Anbindungsverwaltung sieht
  sie dort. Bei einer Ablehnung liest die Person den Grund; ohne Antwort endet eine Anfrage nach 90 Tagen.

## Einrichtung

Im papaia-Stapel ist nichts einzurichten: Das Add-on hängt `${PAPAIA_CONFIG_DIR}/platform`
schreibgeschützt ein. Einstellungen: `docs/operations/configuration.md`
(`PAPAIA_STUDIO_CP_PLATFORM_SERVICES_FILE`, `PAPAIA_STUDIO_CP_PLATFORM_SERVICES_POLL_SECONDS`).
Die Entscheidung steht in ADR-0070.

## Abläufe in papaia Flow freigeben

Meist fragt jemand im Baukasten an; die Anfrage steht unter **Meine Aufgaben** und öffnet **Datenkatalog ›
Ausgehende Ziele** mit ausgefülltem Formular. Sonst wählen Sie dort **Ablauf freischalten**. Sie prüfen Name,
Kennung des Ablaufs und höchste Datenklasse; Adresse und Verbindung kommen von der Plattform. Jemand aus
der Verwaltung gibt das Ziel unter **Richtlinien › Offene Änderungen** frei, bei eingeschaltetem
Vier-Augen-Prinzip eine zweite Person. Beide Schritte brauchen eine frische
Anmeldung. Der Ablauf läuft im Namen der angemeldeten Person; Flow sieht keine App- oder Nutzerkennungen aus Studio.
Signale und ein Flow außerhalb der Plattform: `docs/contracts/studio-flow.md`.
