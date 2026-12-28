# Eine App auf einem Bildschirm zeigen

*English version: [../display.md](../display.md).*

Für alle, die Zahlen auf einen Bildschirm in Halle, Büro oder Besprechungsraum bringen, und für die
Verwaltung, die diesen Bildschirm betreibt. Die Entscheidung dahinter steht in
[ADR-0089](../../adr/0089-display-apps-only-show.md).

## Zwei verschiedene Dinge

| | Anzeige-App | Anzeigeansicht |
|---|---|---|
| Was es ist | Eine Eigenschaft der App: der Abschnitt `display` in `app.screens.json` | Eine Art, jede App zu öffnen: **Auf Bildschirm zeigen** über der App oder die Adresse `/a/<Kurzname>?view=display` |
| Was sie zusagt | Die App enthält nichts, was schreibt, sendet, exportiert, aufnimmt oder ein Modell fragt | Nur das Aussehen: Der Rahmen der Konsole ist ausgeblendet |
| Wofür | Bildschirme ohne Aufsicht | Eine Vorführung oder eine Anzeige-App auf ihrem Bildschirm |

Auf einen unbeaufsichtigten Bildschirm gehören nur **Anzeige-Apps**. Eine gewöhnliche App behält in
der Anzeigeansicht ihre Schaltflächen, und die wirken mit den Rechten der angemeldeten Person.

**Zahlen, die Sie selbst erfassen**, brauchen eine gewöhnliche App: Eine Anzeige-App nimmt nichts entgegen, eine
eigene Tabelle bliebe darin leer. Der Baukasten legt eine solche App mit einer Seite zum Eintragen an, wenn Sie mit
*Anzeige* beginnen und die eigene Tabelle wählen. Tragen Sie die Zahlen an einem Arbeitsplatz ein und öffnen
Sie dieselbe App am Bildschirm mit **Auf Bildschirm zeigen**. An einem unbeaufsichtigten Bildschirm melden Sie ein
Konto an, das die Einträge nur lesen darf.

## Was eine Anzeige-App zeigt

![Anzeige-App in der Anzeigeansicht](../../screenshots/de/app-display-dark-desktop.png)

- Kennzahlen, Diagramme, Tabellen, Statuslisten, Dokumente und Texte in großer Schrift.
- Den Stand der Daten. Die App liest ihre Daten alle 5 Minuten neu oder so oft, wie es beim Bauen
  gewählt wurde (30 Sekunden bis 1 Stunde).
- Eine Seite nach der anderen, wenn beim Bauen eine Zeit je Seite gewählt wurde (10 Sekunden bis
  10 Minuten). Der Wechsel lässt sich per Schaltfläche anhalten; die Pfeiltasten wechseln die Seite.
  Ist am Gerät „Bewegung reduzieren“ eingestellt, startet der Wechsel nicht von selbst.

Lassen sich nicht alle Daten neu lesen, sagt die App „Diese Zahlen sind nicht aktuell“, nennt den
letzten vollständigen Stand und versucht es weiter. Die Leiste darüber sagt, wenn keine Verbindung
besteht oder die Plattform nicht antwortet. Lässt sich eine Anzeige nicht öffnen, weil die Plattform
nicht antwortet, versucht sie es alle 30 Sekunden erneut. Eine neue Version der App erscheint, wenn
die Seite neu geladen wird. Ist die Sitzung beendet, bittet der Bildschirm um eine
Anmeldung und zeigt keine Zahlen mehr.

## Den Bildschirm einrichten

1. Entscheiden Sie, **wer sich anmeldet**. Der Bildschirm zeigt Daten mit den Rechten dieser Person,
   und zwar allen, die vorbeigehen. Nehmen Sie ein Konto, das nur lesen darf, was an dieser Wand
   hängen darf, nicht das Konto einer Führungskraft.
2. Prüfen Sie die **Datenklasse** der App. Zahlen der Klasse `internal` gehören in Räume, die nur
   Beschäftigte betreten; Daten über Personen gehören nicht auf einen Bildschirm im Vorbeigehen.
3. Melden Sie sich am Gerät an, öffnen Sie die App, wählen Sie **Auf Bildschirm zeigen** und dann
   **Vollbild**. Speichern Sie die Adresse als Lesezeichen. Der Browser hält den Bildschirm an, wo er
   das kann; „Der Bildschirm kann sich abschalten“ heißt, dass Sie das Energiesparen
   am Gerät selbst ausschalten müssen.
4. Sperren Sie das Gerät im Kiosk-Modus des Betriebssystems, damit niemand die App verlässt und die
   Sitzung für etwas anderes nutzt. **Anzeige beenden** ist immer erreichbar; das ist gewollt, und
   die Plattform sperrt das Gerät nicht.

**Sitzungen enden** wie überall in Studio: Für Bildschirme gibt es keine Ausnahme von der längsten
Sitzungsdauer. Planen Sie, wer sich neu anmeldet. Eine Daueranmeldung für Bildschirme hat Studio
nicht.
Solange die Anzeigeansicht offen ist, zählt nur die längste Sitzungsdauer, nicht die Abmeldung bei
Untätigkeit: Einen Bildschirm berührt niemand. Die längste Sitzungsdauer beträgt 8 Stunden, wenn der Betrieb
nichts anderes einstellt (`PAPAIA_STUDIO_SESSION_TTL`, höchstens 7 Tage, für alle).

Ein als **Kiosk-Terminal** registriertes Gerät ([kiosk.md](../kiosk.md), englisch) hat keine
Anzeigeansicht und meldet Personen nach kurzer Zeit ohne Eingabe ab. Registrieren Sie einen
Bildschirm, den niemand berührt, nicht als Kiosk-Terminal.

## Was die Plattform nicht kann

- Sie sieht nicht, wer vor dem Bildschirm steht, und verhindert kein Foto davon.
- Sie sperrt weder Browser noch Betriebssystem.
- Eine Anzeige-App über eigene Tabellen trägt im Manifest weiter die gewöhnliche Berechtigung für
  diese Tabellen, weil das Manifest dafür keine nur lesende Form kennt. Die App selbst enthält
  keinen Teil, der schreibt; wer überhaupt schreiben darf, entscheiden die Rechte der Tabelle.
