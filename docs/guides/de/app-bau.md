# Apps bauen

*English version: [../builder.md](../builder.md).*

Diese Anleitung ist für alle, die Apps bauen, ohne Softwareentwickler zu sein. Entwicklerinnen
finden Kommandozeile und SDK in [../developer.md](../developer.md) (Englisch).

## Der erste Besuch

Die **Übersicht** ist die Startseite von Studio. Beim ersten Besuch steht dort die Begrüßung mit
**Führung starten** und **Überspringen**; sie erscheint nur einmal, die Führung können Sie
jederzeit abbrechen und später über die Befehlssuche erneut starten. Darunter zeigt **Ihre erste
App** den Weg in drei Schritten: Vorlage wählen, Spalte ergänzen, teilen und einreichen. Mit
**Neue App** beginnen Sie.

Dürfen Sie noch keine Apps bauen, sagt die Übersicht das in einem Satz und bietet **Baurecht
anfragen** an; die Anfrage geht an die Verwaltung.

## In wenigen Minuten starten

Eine App **für sich selbst** können Sie sofort bauen: ohne Kurs, ohne Ticket, ohne Prüfung.

![Neue App aus einer Vorlage](../../screenshots/de/new-app-light-desktop.png)

1. Öffnen Sie **App bauen** im Menü.
2. Beschreiben Sie in einem Satz, was die App tun soll, oder wählen Sie einen Startpunkt
   (*Dashboard*, *Anzeige*, *Sprach-App*, *Formular / Erfassung*, *Checkliste*, *Liste / Tabelle*
   und, wenn papaia Flow einen freigeschalteten Ablauf anbietet, *Antrag mit Freigabe*)
   oder eine fertige **Vorlage** (*Auftragsübersicht*, *Mängelmeldung*, *Schichtcheckliste*,
   *Inventar*). Vorlagen enthalten Beispielinhalte; ersetzen Sie sie durch Ihre eigenen. Sobald Sie
   etwas beschrieben haben, schlägt der Baukasten einen **Namen** vor, den Sie ändern können, und
   zeigt Apps mit ähnlichem Zweck: Vielleicht gibt es Ihre App schon. Ist auf Ihrer Plattform keine
   Bauhilfe eingerichtet, steht das gleich über dem Feld. Nennen Sie dann unter **Was wird
   erfasst?** die Felder, durch Kommas getrennt (zum Beispiel *Gerät, Ausgeliehen von, Rückgabe
   am*); daraus entsteht der erste Entwurf. Startpunkte beginnen neutral mit Ihrer Beschreibung;
   nur Vorlagen bringen Beispielinhalte mit. *Dashboard* und *Anzeige* fragen zuerst,
   [woher die Zahlen kommen](#woher-die-zahlen-kommen).
3. Passen Sie die App im Baukasten mit Bausteinen an. Die Vorschau zeigt das Ergebnis mit
   **Beispieldaten**. Vorlagen mit Code, darunter *Formular mit Freigabe*, und die
   Kommandozeile finden Sie unter **Für Entwickler**.
4. Nutzen Sie die App. Private Apps landen automatisch im Inventar, damit nichts verloren geht.

Ihre Entwürfe finden Sie unter **Meine Apps** mit dem Filter *Entwürfe und in Prüfung*.

Der Baukasten speichert jede Änderung nach kurzer Zeit selbst. Ob alles gespeichert ist, steht in
der Leiste oben, die beim Scrollen sichtbar bleibt, zusammen mit **Rückgängig**, der Ampel und
**Zur Freigabe einreichen**; schlägt das Speichern fehl, steht es ebenfalls dort. Wollen Sie ihn verlassen, solange
noch etwas ungespeichert ist, fragt er nach: *Speichern und verlassen*, *Ohne Speichern verlassen*
oder bleiben.

**Fehlt eine Angabe**, sagt das Feld es sofort. Leeren Sie etwa einen Spaltennamen, gilt der
bisherige Name weiter, bis Sie einen neuen eingeben; die App bleibt dabei speicherbar. Fehlt etwas,
das sich nicht so überbrücken lässt (zum Beispiel die Spalte für eine Summe), steht über der
Vorschau **„… Angaben fehlen noch“** mit einer Liste. Jeder Punkt führt direkt zum Feld; die Ampel
ist rot, und gespeichert wird erst wieder, wenn nichts mehr fehlt.

Die Bauhilfe teilt nie etwas und gibt einer App nie mehr Rechte. Das können nur Sie, mit
einer Schaltfläche im eigenen Dialog der Plattform.

**Verlauf.** Unter *Verlauf* stehen die Schritte dieser Sitzung (rückgängig zu machen) und, auch
nach einem Neuladen, die früher gespeicherten Schritte. Einen früheren gespeicherten Stand holen Sie
unter **Versionen** zurück. Fügen Sie einen Baustein hinzu, meldet der Baukasten das mit
**Rückgängig**, markiert den Baustein im Aufbau als *Neu* und zeigt ihn in der Vorschau. Eine neue
Spalte erscheint automatisch in den Formularen, die in ihre Tabelle speichern.

## Mit der Tastatur bauen

- In der Vorschau ist jeder Baustein **ein** Tabulator-Halt: Mit den Pfeiltasten (sowie Pos1 und
  Ende) wechseln Sie zwischen Bausteinen, mit Enter wählen Sie einen aus. Bildschirmleser nennen
  ihn wie in der Gliederung, z. B. „Formular: Neue Meldung“, und sagen, welcher ausgewählt ist.
- Felder und Schaltflächen der Vorschau reagieren erst, wenn Sie **Ausprobieren** einschalten.
- In der Gliederung verschieben die Pfeil-Schaltflächen einen Baustein auf der Seite; die
  Schaltfläche mit dem Pfeil nach rechts verschiebt ihn **auf eine andere Seite**.
- **Rückgängig** (Strg+Z, ⌘Z) und **Wiederholen** (Strg+Umschalt+Z, Strg+Y) sagen an, was sie
  rückgängig gemacht oder wiederholt haben.
- Auf dem Smartphone stehen Bausteine und Gliederung oben; der Link **Zur Vorschau** springt direkt
  zur Vorschau.

## Echte Daten verwenden

| Sie möchten | Sie brauchen | Prüfung |
|---|---|---|
| Beispieldaten nutzen | nichts | keine |
| Eine eigene Tabelle hochladen | nichts | keine, aber die Datei bleibt **privat** und wird nach 30 Tagen gelöscht |
| Interne Daten lesen, auf die Sie ohnehin Zugriff haben | Stufe *Für mich bauen* (automatisch) | keine bei privaten Apps |
| Mit dem Team teilen | Stufe *Fürs Team bauen* (30 Minuten) | Prüferin im Team, ≤ 2 Arbeitstage |
| Personenbezogene oder vertrauliche Daten, Daten schreiben, Modell mit Daten | Stufe *Mit Daten bauen* | Dateneigentümer, ≤ 5 Arbeitstage |
| Beschäftigtendaten, besondere Kategorien | *Mit Daten bauen* plus Zusatzberechtigung | Dateneigentümer und Datenschutz (und Betriebsrat) |

Stoßen Sie an eine Grenze, sagt die Plattform, welche Stufe Sie brauchen und wie lange das Modul
dauert. Ihr Entwurf bleibt erhalten.

**Personenbezogene Spalten im privaten Entwurf.** Solange nur Sie die App nutzen, dürfen Sie eine
Spalte als *Personenbezogen* markieren, auch ohne Stufe *Mit Daten bauen*. Bitte markieren Sie
ehrlich: Die Markierung schützt die Daten. Zum Teilen oder Aktivieren brauchen Sie dann die
Stufe *Mit Daten bauen*; der Teilen-Dialog sagt es Ihnen und verlinkt die Qualifikationsseite. In
einer bereits geteilten App lässt sich die Markierung ohne diese Stufe nicht setzen.

Wird eine Änderung nicht gespeichert, sagt die Plattform, warum, und bietet an, nur diesen letzten
Schritt zurückzunehmen. Alle anderen Änderungen bleiben erhalten.

### Warum Ihr Upload nicht geteilt werden kann

Hochgeladene Dateien sind oft Exporte aus anderen Systemen mit schützenswerten Daten. Deshalb
bleiben Uploads privat. Braucht Ihr Team die Daten, bitten Sie den **Dateneigentümer** der Quelle,
sie als *Datensicht* bereitzustellen. Dann lassen sie sich sicher teilen und bleiben aktuell.

### Wenn noch keine Anbindung freigeschaltet ist

Ist für Apps noch keine Anbindung freigeschaltet, steht im Reiter **Daten** unter *Verbundene
Systeme* der Satz „Für Apps ist noch keine Anbindung freigeschaltet.“ mit der Ansprechstelle Ihrer
Installation. Mit **Freischaltung anfragen** geht eine Aufgabe an alle, die Anbindungen
freischalten; sie bleibt offen, bis eine Anbindung für Apps freigeschaltet ist. Eigene Tabellen
können Sie trotzdem anlegen.

## Aus Dateien starten

Haben Sie eine App schon als Ordner oder ZIP-Datei (zum Beispiel mit einem KI-Chat
erstellt), wählen Sie auf der Seite „Neue App“ **Aus Dateien starten** und laden sie hoch. Die
Plattform führt dieselben Prüfungen aus wie bei jeder App und zeigt einen Bericht in einfacher
Sprache. Viele Befunde haben eine Schaltfläche **Beheben** (zum Beispiel „Diagrammbibliothek aus
der geprüften Kopie laden statt aus dem Internet“). Durch das Hochladen wird nichts veröffentlicht.

Damit ein KI-Chat außerhalb der Plattform etwas erzeugt, das die Prüfungen besteht, geben
Sie ihm das **Prompt-Paket** ([templates/prompt-pack](../../../templates/prompt-pack/)): die
Bauregeln auf Deutsch und Englisch, einen Systemprompt, zwei Beispiel-Apps und die Liste der
**geprüften Bibliotheken** (Chart.js, uPlot, Preact mit htm, Pico CSS), die Apps als Dateien
mitbringen dürfen. Geben Sie nie echte Daten in einen externen KI-Chat ein.

Lieber direkt in LibreChat bauen: siehe [builder-chat-clients.md](../builder-chat-clients.md)
(englisch).

## Neue Vorlagen in 0.2

| Vorlage | Wofür | Hinweis |
|---|---|---|
| `form-capture` | Prüfungen und Mängelmeldungen mit Fotos und PDF-Ausdruck | Das Foto kommt aus dem Aufnahmedialog der Plattform; das PDF erzeugt die Plattform |
| `shift-checklist` | Schichtübergaben an gemeinsamen Terminals und auf Smartphones | Große Schaltflächen, keine Namen gespeichert, Einträge auch offline |
| `datev-deadlines` | Fristenlisten aus einem nächtlichen DATEV-Export | Zeigt „Datenstand …“ und warnt, wenn der Export veraltet ist |
| `christmas-bingo` | Bingo auf der Weihnachtsfeier | Spielleitung am Beamer, Karten auf dem Handy, gemeinsamer Stand im App-Speicher, nur Spitznamen, Runden verfallen nach 30 Tagen |

**Fotos** brauchen die Berechtigung `media` mit `capture: [photo]` und eine Datenklasse. Fotos von
Personen oder ihren Arbeitsplätzen sind mindestens `personal`; das bedeutet eine Prüfung auf Stufe H.
**Offline-Eingabe** braucht `spec.offline.tables` und geht nur für Tabellen bis `internal`.

## Woher die Zahlen kommen

Nach **Dashboard** oder **Anzeige** fragt der Baukasten nach der Quelle. Angelegt wird erst etwas, wenn
Sie **App erstellen** wählen.

| Quelle | Was Sie wählen |
|---|---|
| **Funktion eines verbundenen Systems** | Eine lesende Funktion, zum Beispiel eine Liste von Rechnungen. Enthält ihre Antwort mehrere Listen, wählen Sie eine. Pflichtangaben, zum Beispiel ein Jahr, geben Sie als festen Wert an. Die App fragt so viele Einträge an, wie die Funktion in einer Antwort liefert, meist 100; die Zahl ändern Sie im Reiter **Daten**. Hat das System mehr, zählen Anzahl, Summen und Diagramme nur diese und sind als unvollständig gekennzeichnet: Grenzen Sie die Einträge ein oder nehmen Sie eine Datensicht. |
| **Freigegebene Datenquelle** | Eine Datensicht, die Ihre Verwaltung bereitstellt. Ein Pflichtfilter bekommt einen festen Wert oder ein Merkmal aus Ihrer Anmeldung, zum Beispiel Ihre Abteilung. |
| **Eigene Tabelle mit Formular** | Was erfasst wird, durch Kommas getrennt. Sie und andere tragen die Zahlen in der App ein. Darunter steht, welche Felder als Zahl erkannt wurden, zum Beispiel „Umsatz“ oder „Stunden“; nur sie lassen sich zusammenzählen. Die Art eines Feldes ändern Sie später im Reiter **Daten**. |

- Was Sie nicht nutzen dürfen, steht mit dem Grund in der Liste und lässt sich nicht wählen, zum Beispiel
  „benötigt Qualifikation Q3“. Eine Funktion, die eine umfangreichere Angabe verlangt, geht hier nicht.
- Ist noch keine Anbindung freigeschaltet, können Sie das hier anfragen; die eigene Tabelle geht trotzdem.
- **Die erste Seite nutzt die Felder der Quelle**: Anzahl der Einträge, Summe der ersten Zahl, ein Diagramm nach der
  ersten Auswahl oder dem ersten kurzen Text, die Einträge je Monat und eine Liste mit höchstens sechs Feldern; ein
  Dashboard bekommt auch einen Filter. Mit Bausteinen ändern Sie danach alles.
- **Sagt die Quelle nicht, welche Felder sie liefert**, beginnt die App mit der Anzahl der Einträge und der Liste.
  Weitere Bausteine fragen dann nach dem Namen des Feldes.
- Liste, Angaben und Filterwerte ändern Sie später im Reiter **Daten**.

## Zahlenformate

Unter **Zahlenformate** im Reiter **Daten** legen Sie fest, wie die Zahlen eines Feldes aussehen: Zahl, ganze Zahl,
Betrag mit Währung, Prozent oder unverändert, wo es passt mit Nachkommastellen und Einheit. Dieselbe Wahl ohne Stellen
und Einheit steht in den Einstellungen von Kennzahl, Diagramm, Tabelle und Zuständen neben dem Feld. Ein Format gilt
überall, wo die App das Feld zeigt; die Daten selbst bleiben unverändert.

- **Vorschläge** kommen aus Art und Name des Feldes, zum Beispiel ein Betrag für `grand_total`. Sie zeigen ein
  Beispiel und gelten erst nach **Vorschlag übernehmen**. Zahlen, die etwas benennen, etwa Postleitzahl,
  Kundennummer oder Jahr, bekommen keinen; mit **Unverändert** sehen sie genau so aus, wie sie gespeichert sind.
- **Prozent** erwartet Anteile: Aus 0,25 wird 25 %. Steht in Ihren Daten 25 für 25 Prozent, wählen Sie **Zahl** mit
  der Einheit %. Für ganze Zahlen und für Felder eigener Tabellen schlägt der Baukasten genau das vor.
- Eine Kennzahl mit eigener **Darstellung** behält sie; bei „Wie beim Feld festgelegt“ gilt das Format des Feldes. Auch
  eine eigene **Einheit** der Kennzahl geht dem Format des Feldes vor.
- Entfernen Sie eine Datenquelle, gehen die Formate ihrer Felder mit, außer eine andere Quelle hat sie auch.

## Ein Dashboard bauen

Alles hier geht ohne Code, mit Bausteinen im Baukasten. Beginnen Sie auf der Seite „Neue App“ mit
**Dashboard** und [wählen Sie die Quelle](#woher-die-zahlen-kommen), oder nehmen Sie die Vorlage dazu.

![Dashboard mit Filtern, Kennzahlen und Diagrammen](../../screenshots/de/app-dashboard-light-desktop.png)

| Baustein | Was er tut | Gut zu wissen |
|---|---|---|
| **Kennzahl** | Anzahl, Summe, Durchschnitt, kleinster oder größter Wert | Auf Wunsch mit Zielwert, Vergleich mit dem Zeitraum davor und kleiner Verlaufslinie |
| **Diagramm** | Säulen (auch gestapelt), Balken quer, Linie, Fläche, Kreis, Ring | Auf Wunsch Datum nach Tag bis Jahr zusammenfassen, in bis zu 6 Datenreihen aufteilen (der Rest ist „Sonstige“), per Klick auf eine Gruppe auswählen |
| **Filter** | Eine Wahl für alle Bausteine der Seite: ein Wert, mehrere Werte, ein Zeitraum, eine Suche | Gilt nur, solange die App offen ist. Ein Baustein ohne dieses Feld sagt „Nicht gefiltert nach“ |
| **Zustände** | Ein Eintrag je Zeile mit einem Zustand wie „Prüfen“ oder „In Ordnung“ | Die erste passende Regel entscheidet; jeder Zustand hat einen Text und eine Form, nie nur eine Farbe |

- **Vergleiche sind gerecht.** Am 10. März vergleicht „Monat“ den 1. bis 10. März mit dem 1. bis
  10. Februar, nicht mit dem ganzen Februar. Nennen die Daten nur den Monat, zählt der Monat davor
  ganz, und die App sagt das. Fehlen frühere Werte, steht dort „kein Vergleich“. Ein Vergleich nach
  Tagen braucht eine Uhrzeit im Datumsfeld: Ohne sie zeigt die App heute und den ganzen gestrigen Tag
  nebeneinander und wertet nicht.
- **Besser ist** sagt, welche Richtung einer Kennzahl als Verbesserung gilt: ein höherer Wert, ein niedrigerer
  Wert oder keine Wertung. Ohne Wertung sagt der Vergleich nur „höher“ oder „niedriger“ und der Zielwert nur den
  Abstand. Solange Sie nichts wählen, hat eine Kennzahl, deren Feld oder Bezeichnung Kosten oder Ausgaben nennt
  („Materialkosten“, `reise_aufwand`), keine Wertung; jede andere zählt einen höheren Wert als besser.
- **Die große Zahl zählt alles**, nicht nur den Zeitraum des Vergleichs. Vergleich und
  Verlaufslinie nennen ihre Zeiträume; ein Filter auf ihr eigenes Datum ändert sie nicht, andere
  Filter schon.
- **Bei Zeiträumen bleiben die neuesten.** Ein Diagramm über die Zeit zeigt die neuesten Zeiträume
  bis zu seiner Grenze und sagt, wie viele es gibt; Monate ohne Einträge zählen als 0. Andere
  Diagramme fassen die kleinsten Gruppen als „Sonstige“ zusammen, Kreis und Ring ab der siebten.
- **Funktionen** verbundener Systeme bringen ihre Feldnamen mit, wenn die Anbindung ihre Antwort
  beschreibt; sonst tippen Sie die Namen ein. Enthält die Antwort mehrere Listen, wählen Sie im Reiter
  **Daten** die mit den Einträgen.
- **Kürzel anderer Systeme** wie `paid` bekommen im Reiter **Daten** unter **Bezeichnungen für Werte**
  lesbare Namen.
- **Große Vorschau** zeigt die Seite in der Breite eines echten Bildschirms; die Desktop-Vorschau ist
  dafür verkleinert.
- **Zahlen aus papaia Data** rechnet Data, je Gruppe eine. Summen und Anzahlen von Gruppen lassen sich
  zusammenzählen, der kleinste und der größte Wert heraussuchen. Ein Durchschnitt oder die Anzahl
  verschiedener Werte lässt sich nicht aus Gruppen berechnen: Der Baustein zeigt dann „Dieser Wert
  lässt sich nicht aus Gruppen zusammenrechnen. Bitte in Data ohne diese Aufteilung abfragen.“ statt
  einer falschen Zahl. Kreis, Ring und gestapelte Säulen brauchen Zahlen, die sich zusammenzählen
  lassen; die Tabelle darunter zeigt immer jede Gruppe.
- **Listen zeigen höchstens die neuesten 2000 Einträge** einer App-Tabelle. Kennzahlen, Diagramme und
  Anzahlen gelten für alle Einträge. Ist das nicht möglich oder meldet eine Quelle, dass ihre Antwort
  unvollständig ist, sagt der Baustein das. Bitten Sie bei großen Quellen außerhalb der App den
  Dateneigentümer um eine Datensicht, die schon zusammenzählt, oder nutzen Sie eine Kennzahl aus
  papaia Data.
- **Als CSV herunterladen** schreibt die Tabelle so, wie sie angezeigt wird: die Spaltenbezeichnungen als
  Überschriften, die Bezeichnungen für Werte statt Kürzeln, Zahlen und Datum in der Schreibweise der Sprache (auf
  Deutsch mit Semikolon, Dezimalkomma und TT.MM.JJJJ), in UTF-8 mit Byte-Order-Mark, sodass eine
  Tabellenkalkulation die Datei per Doppelklick richtig öffnet. Negative Zahlen bleiben Zahlen. Apps und Systeme,
  die das Rohformat brauchen, rufen `export.create` ohne Layout auf.
- **Suche und Filter bestimmen, was in die Datei kommt.** Blenden sie Einträge aus, fragt die Tabelle neben ihren
  Knöpfen, welche Einträge in die Datei kommen: nur die angezeigten (voreingestellt) oder alle. Das gilt für den
  Download und für eine Importdatei. Bis zu 1.000 angezeigte Einträge einer App-Tabelle lassen sich einzeln
  wählen; bei mehr grenzen Sie die Suche weiter ein oder nehmen alle.
- **Ein Filter ist kein Schutz.** Der Browser hat alle Einträge schon erhalten, und ein Download aller Einträge
  enthält sie alle. Was jemand nicht sehen darf, müssen die Datensicht, die Rechte der Tabelle oder die Anbindung
  zurückhalten.

## Eine Anzeige-App bauen

Eine Anzeige-App hängt auf einem Bildschirm und zeigt nur Daten. Beginnen Sie auf der Seite „Neue
App“ mit **Anzeige**, oder wandeln Sie eine App mit **Nur anzeigen** um; der Baukasten sagt vorher,
was dabei entfernt wird. Formulare, Checklisten, Abläufe, eigene Anträge, zugewiesene Einträge, Fragefelder, Filter, eigener Code,
bearbeitbare Tabellen, Schaltflächen in Zeilen, Export und Sprache sind darin nicht möglich;
Baukasten und Prüfung lehnen sie ab.

**Eine Anzeige braucht Firmendaten als Quelle**: eine Datensicht oder eine Funktion eines verbundenen
Systems. Der Startpunkt fragt danach. Eine eigene Tabelle der Anzeige bliebe leer: In einer Anzeige kann
niemand etwas eintragen, und keine andere App schreibt hinein. Wählen Sie **Eigene Tabelle mit Formular** oder
beginnen Sie mit der Vorlage oder einer Beschreibung, bekommen Sie deshalb eine gewöhnliche App mit einer Seite zum
Eintragen. Nach der Freigabe bringen Sie sie mit **Auf Bildschirm zeigen** auf den Bildschirm; ihre
Schaltflächen bleiben dort benutzbar. Wandeln Sie eine App mit eigener Tabelle selbst in eine Anzeige um, sagt der
Baukasten, dass die Anzeige leer bleibt.

Sie wählen, wie oft die Daten neu gelesen werden, ob die Seiten wechseln, ob eine Uhr zu sehen ist
und ob die Anzeige hell oder dunkel ist. **Alle vor dem Bildschirm sehen die Daten mit den Rechten
der Person, die sich dort angemeldet hat.** Wählen Sie Daten, die zum Ort passen. Den Bildschirm
einrichten: [anzeige.md](anzeige.md).

## Eine Sprach-App bauen

Eine App lässt sich per Sprache bedienen oder indem man dieselben Worte tippt. Beginnen Sie auf der
Seite „Neue App“ mit **Sprach-App**, oder schalten Sie in einer vorhandenen App **Mit Sprache
bedienen** ein; der Baukasten kann passende Befehle vorschlagen. Sie treffen drei Entscheidungen:

1. **Wie sensibel sind die gesprochenen Worte?** Das ist die Datenklasse des Sprachteils. Wird über
   Personen gesprochen, wählen Sie mindestens `personal`. Die Aufnahme geht nur an ein Modell, das
   für diese Klasse freigegeben ist, und die Klasse kann die Risikostufe der App erhöhen.
2. **Welche Befehle?** Höchstens 40, jeder mit 1 bis 8 Formulierungen. Ein Befehl kann eine Seite
   öffnen, einen Filter setzen, die Filter zurücksetzen, die Daten neu laden, eine Kennzahl oder
   einen Status vorlesen oder Worte in ein Formularfeld schreiben. Seitentitel, „Aktualisieren“,
   „Filter zurücksetzen“ und „Hilfe“ gehen ohne Einrichtung.
3. **Diktieren?** Wenn Sie es erlauben, kann man in die Textfelder der Formulare diktieren.

**Kein Befehl speichert, sendet oder löscht etwas.** Nach dem Diktieren liest die Person den Text
und drückt selbst auf Speichern. Befehle werden Wort für Wort verglichen (Groß- und Kleinschreibung,
Umlaute und Satzzeichen zählen nicht); die längste Formulierung gewinnt, geraten wird nicht. Enthält
eine Frage nach einer Zahl mehr als die Formulierung, zum Beispiel einen Ort, nennt die App keine
Zahl, sondern die Wörter, die sie nicht verstanden hat. Wählen
Sie Formulierungen, die verschieden klingen, und probieren Sie sie durch Tippen aus.

Die Spracherkennung braucht ein Modell, das Ihre Verwaltung einrichtet
([sprache.md](sprache.md)). Ohne dieses Modell funktioniert die App weiter: Sie sagt, dass die
Spracherkennung nicht eingerichtet ist, und man tippt. Mit **Ausprobieren** lassen sich die Befehle
in der Vorschau eintippen; sie arbeitet mit Beispieldaten und nimmt nie auf.

## Apps für das Handy

- **Vorschau:** Wählen Sie über der Vorschau **Telefon**. Die Seiten rücken in eine Leiste am unteren Rand,
  und die Zeilen einer Tabelle werden zu Karten. Das geschieht von selbst; Sie stellen nichts ein.
- Halten Sie die Titel der Seiten kurz, und stellen Sie die wichtigsten nach vorn: Fünf passen in die
  Leiste. Ab sechs bleiben vier dort, und **Mehr** zeigt die übrigen.
- **Name, Symbol und Farbe** für den Startbildschirm stehen unter **Einstellungen**, **Auf dem Handy**. Sie
  gelten ab der nächsten veröffentlichten Version. Ohne Auswahl behält die App ihren Namen und bekommt ein
  schlichtes Symbol.
- **Auf dem Handy öffnen** über der Vorschau zeigt einen QR-Code, sobald die App eine veröffentlichte
  Version hat.
- Benutzer finden **Als App auf dem Handy speichern** in der Leiste über der App. Solange die App offen
  ist, nimmt die Statusleiste des Handys die Farbe ihres Symbols an. Die Oberfläche hält die App von der
  Kerbe oben und der Linie am unteren Rand frei; Ihre App braucht dafür nichts Eigenes.
- Von einer App bleibt auf dem Handy nichts außer Einträgen in Tabellen, die Sie für die Erfassung ohne
  Verbindung freigeben ([offline.md](../offline.md#what-is-stored-on-the-phone), Englisch).
- Apps aus der Zeit vor 0.3.0 bekommen Leiste und Karten mit ihrer nächsten Version.

Es sind Web-Apps: Man fügt sie im Browser hinzu, nicht über einen App-Store.

## Dateien aufbewahren

Ein Feld vom Typ **Datei** bewahrt ein Dokument auf, das eine Person auswählt (PDF, Bild, Text oder CSV,
Word, Excel, PowerPoint ohne Makros). Die Plattform prüft es am Inhalt, kann es auf Schadsoftware
prüfen und gibt es nur als Download heraus. Mehr in [dateien.md](dateien.md).

## Hilfe am Terminal oder auf dem Handy

Die Vorlage **Hilfe am Terminal** fragt eine Funktion der Wiki-Anbindung und zeigt die Antwort mit
ihren Quellen. Im Fragefeld können Sie eine Tabelle und eine Textspalte für Fragen angeben, auf die es
**keine Antwort** gab: Dann gibt die Person die Frage mit einer Schaltfläche weiter, und nur die Frage
wird gespeichert. Die Vorlage sammelt sie in „Weitergegebene Fragen“; wer zuweisen darf, gibt jede an
jemanden, der sie unter „Fragen an mich“ und in „Meine Aufgaben“ sieht, die Antwort ins Wiki schreibt
und das bestätigt. Die Funktion der Anbindung wählen Sie in der Quelle des Fragefelds. An einem
gemeinsamen Terminal braucht eine **Gruppe** das Recht, Fragen hinzuzufügen; eine Freigabe für alle,
mit denen die App geteilt ist, zählt dort nicht. Dort zeigt die App nur das Fragefeld; „Fragen an mich“
und „Fragen zuweisen“ sind für eigene Geräte. Über eine neue Frage wird noch niemand benachrichtigt: Wer
zuweist, schaut in „Fragen zuweisen“. Nichts davon geht an einen Prozess von papaia Flow.

## Dokumente auslesen und auf Gefahrgut prüfen

Mit dem Baustein **Dokument auslesen** fotografiert man ein Papier oder wählt ein PDF. Ein Modell schreibt
den Text ab und füllt Ihre Felder aus; die Person vergleicht jeden Wert mit der Seite daneben, berichtigt
ihn und speichert erst dann. Am schnellsten beginnen Sie mit der Vorlage **Lieferschein prüfen**.

1. **Modell.** Sie sehen die Modelle, die Bilder lesen. Gibt es keines, muss Ihre Verwaltung eines
   einrichten ([dokumente.md](dokumente.md)). Sie können weiterbauen; bis dahin füllen die Personen die
   Felder selbst aus.
2. **Tabelle und Felder.** Jedes geprüfte Dokument wird ein neuer Eintrag. Wählen Sie die Spalten zum
   Auslesen. Ein Hinweis wie „oben rechts, beginnt mit LS“ hilft dem Modell und den Personen.
3. **Höchstzahl der Seiten.** Eine bis acht. Ein längeres Dokument wird abgelehnt, damit niemand einen Teil
   für das Ganze hält.
4. **Bild und Text behalten**, wenn jemand später etwas nachsehen möchte. Beides kann Namen enthalten:
   Wählen Sie die Klasse der Tabelle danach, denn sie entscheidet, welches Modell die Seiten lesen darf.
5. **Auf Gefahrgut prüfen.** Feste Regeln achten auf UN-Nummern, Klassen, Verpackungsgruppen, Tunnelcodes,
   begrenzte Mengen und andere Hinweise, im Text und in den Feldern. Mit einer Tabelle Ihrer Artikel und
   deren UN-Nummern weist die App auch auf Ware hin, deren Papiere nichts sagen.
6. **Auf gefährlichen Abfall prüfen.** Achtet auf Abfallschlüssel mit Stern („17 06 05*“) und auf Wörter wie
   Asbest oder Teer. Hat ein Schlüssel immer einen Stern und wurde keiner gelesen, sagt die App das. Das ist
   eine andere Frage als Gefahrgut; schalten Sie beides ein, wenn Sie beide Antworten brauchen.
7. **Ampel nach eigenen Grenzwerten.** Tragen Sie Regeln ein, zum Beispiel „Blei ist größer als 700: Schlecht,
   zu viel Blei“. Die erste zutreffende Regel entscheidet. Ordnen Sie also von streng nach locker und enden Sie
   mit einer Regel, die „Gut“ bedeutet. Nennen Sie das Feld, in dem die Einheit steht: Einheiten werden genau
   verglichen und nie umgerechnet. Ein fehlender Wert oder eine andere Einheit ergibt *nicht entscheidbar*, nie
   ein gutes Ergebnis. Ebenso ein Ja/Nein oder eine Auswahl, die so nicht im Text steht: Die Regel zählt erst, wenn
   jemand **Wert stimmt** gedrückt oder den Wert geändert hat. Die Grenzwerte sind Ihre; papaia Studio liefert keine. Die Vorlage
   **Laborwerte prüfen** hat die Felder schon und wartet auf Ihre Regeln.
8. **Annahmewege.** Statt einer Ampel legen Sie die Wege an, die ein Material nehmen kann, den besten zuerst, zum
   Beispiel eigene Verwertung, Verfüllung, eigene Deponie und eine fremde Deponie mit Preis. Jeder Weg bekommt je
   Parameter einen Höchst- oder Mindestwert; ein neuer Weg beginnt als Kopie des vorigen. Die App nennt den ersten
   Weg, dessen Grenzwerte alle eingehalten sind, und die Werte, an denen die besseren scheitern. Ein fehlender oder
   nicht bestätigter Wert hält die Prüfung an: *nicht entscheidbar*. Grenzwerte und Annahmewege lassen sich nicht
   zusammen einschalten. Die Vorlage **Annahme mineralischer Abfälle prüfen** bringt erfundene, als solche markierte
   Beispielgrenzwerte mit; eine fachkundige Person ersetzt sie, bevor sich jemand auf die App verlässt
   ([ADR-0112](../../adr/0112-acceptance-routes-checked-in-order.md)).
9. **Was ausgelesen wird.** Statt einer Seite kann man einen Satz tippen, etwa „Bauschutt für die Baustelle
   Nord, Kennzeichen …“, und erhält einen Entwurf der Felder. Diktieren geht, wenn es in den Einstellungen zur
   Sprache eingeschaltet ist.

Jede Prüfung kennt vier Ergebnisse: *Hinweise gefunden*, *möglich*, *keine Hinweise gefunden* und *nicht
lesbar*. **Sie sagt nie, dass kein Gefahrgut dabei oder dass Abfall ungefährlich ist.** Ein Modell kann eine Zeile übersehen, und die
Regeln sehen nur, was es abgeschrieben hat. Es entscheidet eine dafür ausgebildete Person; bauen Sie keinen
Ablauf, der diese Person auslässt.

Eine App mit diesem Baustein nutzt ein Modell. Nach dem Lesen ihrer Tabellen warten das Ändern von
Einträgen, das Abhaken einer Checkliste und das Senden auf eine Bestätigung. Legen Sie solche Teile in eine
eigene App, wenn das stört.

## Teilen

1. Klicken Sie im Baukasten auf **Zur Freigabe einreichen**. Der erste Schritt fragt: **Wer soll die
   App nutzen?** – *Nur ich*, *Mein Team*, *Meine Abteilung* oder *Alle im Unternehmen*. Jede Karte
   sagt, was die Wahl bedeutet und ob jemand die App vorher prüft. Reicht Ihre Stufe für eine Wahl
   noch nicht, steht dort, welche Stufe Sie brauchen. Eine Testgruppe (bis 5 Personen) legen Sie
   unter *Einstellungen* fest. Dort stehen im Baukasten nur Name, Beschreibung, Team, Bedeutung für
   den Betrieb, Reichweite und Aufbewahrung; jede Reichweite sagt, wer vorher prüft. Kurzname,
   Schlagwörter, Zweckkategorie und Prüfkennzeichen finden Sie in der Code-Ansicht.
2. Danach zeigt die Plattform:
   - was sich beim Datenzugriff geändert hat,
   - ein kurzes **Datenblatt**: Sie beantworten *Wofür ist die App?* und *Wie lange müssen Einträge
     aufbewahrt werden?*,
   - die Prüfergebnisse (Ampel).
3. **Einreichen.** Vorher steht dort in einem Satz, wer die Version freigibt und bis wann, oder dass niemand sie freigeben
   muss. Dateien, die Sie hochgeladen haben, gibt immer jemand frei. Die Bestätigung nennt, wer die App nutzen kann. Ist die App gleich freigegeben,
   öffnen Sie sie mit **App öffnen** oder kopieren den Link mit **Link kopieren**.

### Teilen nach Gruppe und Zurücknehmen

Unter **Meine Apps** › App › **Teilen** steht, wer die App öffnen darf. **Teilen** öffnet den
Dialog mit vier Wahlen: *Nur ich*, *Benannte Personen*, *Gruppen aus dem Verzeichnis* (mit
Anzeigenamen aus der Benutzerverwaltung; technische Gruppen erscheinen nicht) und *Ganze
Organisation*. Ihre eigenen Gruppen stehen zuerst; bei mehr als zwölf Gruppen suchen Sie nach dem
Namen. Liest die App aus Anbindungen, steht im Dialog: „Jede Person sieht in dieser App nur die
Daten, die sie in … selbst sehen darf. Ihre Daten werden nicht weitergegeben.“ Je App-Tabelle steht
eine Zeile, wer lesen und wer schreiben darf.

- Eine **Erweiterung** (neue Gruppe, Person oder die ganze Organisation) wird mit der nächsten
  Prüfung wirksam. Reichen Sie dazu eine Version ein, mit einem anderen Nutzerkreis als *Nur ich*:
  Eine App nur für Sie wird nicht geprüft. Solange ein Eintrag wartet, wird jede andere Version geprüft,
  auch wenn sich nichts geändert hat. Verlangen die Freigaberegeln für Team-Apps keine Freigabe, gilt die
  Erweiterung sofort; für die ganze Organisation oder sehr viele Personen gibt trotzdem jemand frei.
- **Nur ich** und **Teilen zurücknehmen** wirken sofort, ohne Prüfung. Wer nur über das
  zurückgenommene Teilen Zugriff hatte, verliert ihn binnen einer Minute. Die Daten der App
  bleiben erhalten.
- Das Teilen hängt an der Kennung der Gruppe, nicht an ihrem Namen. Benennt die Verwaltung eine
  Gruppe um, bleibt das Teilen bestehen.
- Verlässt die verantwortliche Person das Unternehmen, bleibt die App für die Empfänger nutzbar und
  ist als „Eigentümer nicht mehr aktiv“ gekennzeichnet. Teilen *an* deaktivierte Konten wirkt
  nicht mehr.
- Bis zum ersten wirksamen Teilen gilt der Nutzerkreis, den Sie beim Einreichen gewählt haben. Die Seite
  **Teilen** nennt ihn; **Zugriff beenden** nimmt ihn sofort zurück. Danach entscheidet nur noch die
  Liste unter **Teilen**, auch wenn Sie beim Einreichen wieder einen Nutzerkreis wählen. Der Dialog
  sagt Ihnen das.

Wartet die Einreichung auf eine Freigabe, zeigt die Ampel im Baukasten *Eingereicht am …, wartet auf
Freigabe*, für wen die App danach nutzbar ist, welche Freigaben noch fehlen und bis wann. Dasselbe steht
unter **Meine Apps** › App › **Versionen**, bei einer Ablehnung mit der Begründung und bei einem Einspruch
des Betriebsrats mit dessen Begründung. Mit **Einreichung zurückziehen** nehmen Sie die
Anfrage selbst zurück, etwa weil Sie noch etwas ändern wollen; sie verschwindet aus der Liste der
Prüfenden, und Sie können später neu einreichen. Unter *Meine Apps* sehen Sie, ob eine freigegebene
Version weiterläuft, während eine neue Version wartet. Bei einer Ablehnung sehen Sie den Grund.

**Kritikalität:** Ab Team-Apps geben Sie an, wie schlimm ein Ausfall der App wäre (*niedrig*,
*mittel*, *hoch*). Bei *hoch* nennen Sie eine Notfallkontaktperson.

## Für Assistant bereitstellen

Assistant (zum Beispiel in Teams) kann Ihrer App Fragen stellen, wenn Sie das erlauben. Unter
*Einstellungen → Für Assistant bereitstellen* steht jede Datensicht, die Ihre App liest, und jede
eigene Tabelle mit Zugriff. Ein Häkchen erlaubt **eine lesende Frage** dazu; ohne Häkchen bleibt
die App für Assistant unsichtbar.

- Assistant antwortet immer für eine Person und nur mit Zeilen, die diese Person selbst sehen
  darf, und ändert nichts.
- In Gruppenräumen bis 100 Mitglieder sieht der Raum nur, was jedes Mitglied sehen darf. Darf
  das nicht jedes Mitglied, zeigt Assistant nur eine Zusammenfassung und einen Link zur App.
  Was in die Zusammenfassung darf, legen Sie im vollen Baukasten fest (`group_summary`: die
  Anzahl und höchstens drei Spalten bis „intern“). In größeren Gruppenräumen gehen nur
  öffentliche Daten hinaus.
- Ihr Regelwerk legt fest, wie sensibel Antworten höchstens sein dürfen (Vorgabe: intern). Darüber
  lässt sich das Häkchen nicht setzen.
- Das Bereitstellen braucht eine Prüfung, mindestens Stufe T (bei personenbezogenen Daten Stufe H).
  Ändern Sie die Frage später, wird sie neu geprüft.

Im vollen Baukasten geben Sie der Frage einen Namen in einfachen Worten, Beispielsätze („Welche
Mängel sind offen?“) und die höchste Zeilenzahl (1 bis 50). Beispielsätze helfen Assistant,
Ihre App zu finden. Fehlen sie, zeigt die Prüfung einen Hinweis.

In der Datei sieht eine Frage so aus:

```yaml
spec:
  assistant:
    queries:
      - name: open_defects
        title: { de: Offene Mängel }
        examples: { de: ["Welche Mängel sind offen?"] }
        source: { table: defects }
        params: { site: { from_input: site } }
        inputs:
          - { name: site, title: { de: Standort }, values: [Nord, Süd] }
        columns: [title, status, due]
        max_rows: 20
        group_summary: { columns: [status] }   # optional, für Gruppenräume
```

Werte aus der Anmeldung (`from_claim`) kann die fragende Person nicht überschreiben.
`group_summary` nennt, was ein Gruppenraum sieht, wenn nicht jedes Mitglied die Zeilen sehen darf:
die Anzahl (`count`, Vorgabe an) und höchstens drei der ausgewählten Spalten, keine über „intern“.
Ohne `group_summary` bekommt der Raum dann nur den Link zur App.

**Aus dem Chat bauen:** Assistant kann aus Ihrer Beschreibung einen Entwurf vorbereiten und
schickt Ihnen einen Link. Öffnen Sie ihn, sehen Sie unter *Neue App* den Vorschlag; erst mit
**Entwurf anlegen** entsteht eine private App. Teilen geht wie immer über die Prüfung.

## Eine App ändern

Jede Änderung ergibt eine neue Version. Betrifft sie nur Texte oder Gestaltung, geht sie ohne neue
Prüfung live (manche werden stichprobenartig nachgeprüft). Ändert sie, welche Daten die App nutzt,
kommen speichernde Formularfelder hinzu oder ändert sich der Nutzerkreis, prüft jemand erneut.

Unter **Versionen** können Sie jederzeit zu einer früheren Version zurück. Hat eine neuere Version
die Tabellenstruktur geändert, warnt die Plattform und sichert die Daten vorher.

### Bausteine aktualisieren

Eine App behält die Bausteine, mit denen sie gebaut wurde. Gibt es neuere, zeigt die Seite der App
den Abschnitt **Bausteine** mit den Versionen und dem, was sich ändert. **Bausteine aktualisieren**
legt einen neuen Stand des Entwurfs an: Bildschirme, Code und Einstellungen bleiben, nur die
Bausteine werden ersetzt, und die Prüfung läuft erneut. Live geht der neue Stand wie jede Änderung
über den üblichen Freigabeweg; bis dahin läuft die freigegebene Version unverändert weiter. Wurden die
Bausteine von Hand geändert, ersetzt Studio sie nicht.

## Antrag mit Freigabe

Jemand füllt ein Formular aus, jemand anderes entscheidet, und wer gefragt hat, sieht die Antwort.
Das erledigen zwei Bausteine zusammen mit papaia Flow, ohne Code:

- **Ablauf starten** zeigt die Felder eines Ablaufs und sendet sie. Danach steht dort der Stand des
  Antrags, solange die Seite offen ist: in Bearbeitung, wartet auf eine Entscheidung, genehmigt,
  abgelehnt, abgeschlossen oder ohne Ergebnis beendet.
- **Meine Anträge** listet die eigenen Anträge aus dieser App mit Datum, Laufnummer und Stand, die neuesten
  zuerst, 90 Tage lang. Anträge anderer sieht niemand.

So bauen Sie es:

1. Wählen Sie den Startpunkt **Antrag mit Freigabe**, oder fügen Sie in einer App **Ablauf starten**
   und danach **Meine Anträge** hinzu.
2. Wählen Sie in den Einstellungen des Bausteins den **Ablauf**. Die Liste enthält die Abläufe aus
   papaia Flow, die Sie starten dürfen. Seine Felder werden übernommen: Text, Zahl, Datum, Ja/Nein,
   Auswahl. Ändern können Sie Beschriftungen, Titel, den Text der Schaltfläche und die Bestätigung.
3. Steht beim Ablauf „noch nicht freigeschaltet“, wählen Sie **Freischaltung anfragen**. Die Verwaltung
   bekommt eine Aufgabe; sie schaltet den Ablauf frei. Sie können so
   lange weiterbauen; senden lässt sich ein Antrag erst nach der Freischaltung. Lehnt die Verwaltung ab,
   zeigt der Baustein, wann und warum.

Gut zu wissen:

- **Zum Einreichen der App** brauchen Sie die Stufe *Mit Daten bauen*, weil sie Eingaben an ein anderes
  System sendet, und die App wird geprüft. Bauen und Ausprobieren gehen ohne.
- **Wer entscheidet, steht in papaia Flow**, nicht in der App. Der Ablauf läuft im Namen der Person, die
  den Antrag sendet; wer entscheidet, bekommt die Aufgabe in papaia Flow und in den Aufgabenlisten von
  papaia.
- **Der Ablauf ändert sich?** Der Baustein sagt es und bietet **Erneut übernehmen** an. Ihre
  Beschriftungen bleiben.
- **Ein Ablauf, der nicht passt**, etwa weil er eine Datei verlangt, wird mit den Angaben genannt, die
  ein Baustein nicht abfragen kann. Nutzen lässt er sich, sobald der Ablauf sie nicht mehr braucht.
- **Ohne papaia Flow** bleiben beide Bausteine in der Auswahl, und ein Satz sagt, warum sie sich nicht
  nutzen lassen. Apps, die sie schon haben, bleiben unverändert und sagen „Stand gerade nicht
  verfügbar“.
- **Eine Eingabe, die der Ablauf nicht annimmt**, wird im Formular mit dem Grund markiert. Die Eingaben
  bleiben erhalten.
- Hat die App Daten gelesen, die höher eingestuft sind, als das Ziel erlaubt, wird nichts gesendet.

## Einträge, die an einen Ablauf weitergehen

Das passt, wenn Einträge in der App bleiben sollen **und** jemand anderes damit weiterarbeitet, zum Beispiel wenn
Fahrer Aufträge erfassen. Die Vorlage **Aufträge für Fahrer** zeigt es fertig: Kennzahlen, die erfassten
Aufträge mit ihrem Stand und ein Formular mit Kunde, Abholung, Lieferung, Termin, Ware, Gefahrgut und Foto.
Zwei weitere Seiten zeigen jedem Fahrer seine Aufträge für heute und lassen die Disposition sie zuweisen.

In den Einstellungen eines **Formulars** unter **Nach dem Speichern**:

- **An einen Ablauf übergeben**: Jeder gespeicherte Eintrag startet einen Ablauf in papaia Flow. Wählen Sie zu
  jedem Feld des Ablaufs die passende Spalte; Spalten mit gleichem Namen sind schon zugeordnet.
- **Ein Foto lässt sich nicht übergeben.** Geben Sie einem Textfeld des Ablaufs stattdessen **Link zum Eintrag**.
  Wer entscheidet, öffnet den Link, meldet sich an und sieht Eintrag und Foto, wenn er den Eintrag in der App
  sehen darf.
- **Auch ohne Verbindung erfassen**: Neue Einträge warten verschlüsselt auf dem Gerät. Das geht bis zur Stufe
  „Intern“ und ohne personenbezogene Spalten. Fotos brauchen eine Verbindung.

**Meine Anträge** kann statt der gesendeten Anträge die Einträge der Tabelle zeigen. Bei jedem Eintrag steht dann
sein Stand:

| Stand | Bedeutung | Was die Person tun kann |
|---|---|---|
| Gespeichert, noch nicht übergeben | Es wurde nichts gestartet: Der Ablauf ist noch nicht freigeschaltet, papaia Flow war nicht erreichbar oder hat den Eintrag abgelehnt. Oder jemand hat den Eintrag geändert, bevor er noch einmal gesendet wurde; Studio zeigt dann, was hinausgeht, und fragt nach | **Jetzt übergeben** |
| Übergabe noch nicht bestätigt | papaia Flow hat nicht geantwortet. Der Ablauf läuft vielleicht schon | **Erneut prüfen**; das startet nie einen zweiten |
| In Bearbeitung, wartet, genehmigt, abgelehnt, ... | Der Stand in papaia Flow | nichts |
| Übergeben | Der Eintrag einer anderen Person. Was daraus wurde, zeigt papaia Flow denen, die es sehen dürfen | nichts |

**Bevor es den Ablauf gibt**, können Sie die App schon verwenden. Einträge werden gespeichert und warten in der
Liste. Hat die Verwaltung den Ablauf freigeschaltet, übergibt jede Person ihre eigenen.

**Zwei Beispiel-Abläufe** passen zu den Vorlagen: [Fahrauftrag](../examples/flow-driver-order.yaml) zu *Aufträge für
Fahrer* und [Lieferschein](../examples/flow-delivery-note.yaml) zu *Lieferschein prüfen*. Die Verwaltung von
papaia Flow trägt Ordner, Dienstkonto und Gruppen des Hauses ein und gibt den Ablauf dort frei. Felder und Link
passen zu den Vorlagen, Sie müssen nichts zuordnen. In der Aufgabe steht der Link neben den Werten
(`details` im Freigabeschritt):

```yaml
details:
  Auftrag: "${trigger.data.order_link}"
```

Wer entscheidet, muss die Einträge der App sehen dürfen, sonst öffnet der Link nichts.

**Wer was sieht:** Wählen Sie beim Teilen, dass alle Einträge hinzufügen und nur die eigenen sehen. Für die
Disposition, die alle sieht, wechseln Sie oben auf **Code**, öffnen `papaia-studio.yaml` und dort **Einstellungen ›
Speicher**. Wählen Sie unter **Weitere Gruppe** deren Gruppe, wenn Sie ihr nicht angehören, und haken Sie sie bei *Wer
darf lesen* an. Beim Einreichen wählen Sie dann **Festgelegte Rechte beibehalten**. Übergeben kann einen Eintrag nur, wer ihn erfasst hat.

### Einträge für eine bestimmte Person

Arbeit kommt auch in der anderen Richtung: Jemand plant sie und gibt sie einer Person, etwa einen Auftrag einem
Fahrer. Fügen Sie den Baustein **Zugewiesene Einträge** zweimal hinzu:

- **Was der Person zugewiesen ist, zum Bestätigen.** Mit einer Datumsspalte beginnt die Liste mit heute und mit
  dem, was von vorher noch offen ist. Jeder Schritt ist ein Knopf, etwa **Angenommen** und **Erledigt**; die Zeit
  wird festgehalten, und je Schritt können Sie ein Foto erlauben.
- **Alle Einträge, zum Zuweisen.** Wählen Sie eine Person und drücken Sie **Zuweisen**. Zur Wahl stehen Personen, die die
  App öffnen können und darin Einträge sehen und bearbeiten dürfen. **Zurücknehmen** macht den Eintrag wieder frei.
  Geben Sie einen schon bestätigten Eintrag einer anderen Person, entfällt die Bestätigung; der Verlauf behält sie.
  Hinter Personen mit demselben Namen steht ein kurzes Kürzel, in der Liste dasselbe wie in der Rückfrage vor dem
  Zuweisen. Wurde ein Eintrag zusammen 500-mal zugewiesen und zurückgenommen, legen Sie ihn neu an.

Einen neu zugewiesenen Eintrag findet die Person auch unter **Meine Aufgaben**, ebenso in den anderen Modulen der
Plattform, bis der erste Schritt bestätigt ist. Die Aufgabe nennt die App und nichts aus dem Eintrag; eine E-Mail
gibt es nicht.

Solange ein Eintrag zugewiesen ist, kann die Person ihn nur bestätigen. Den Inhalt ändert, wer alle Einträge
bearbeiten darf. Der **Verlauf** zeigt, wer wann zugewiesen, geändert und bestätigt hat; Namen sieht nur, wer zuweist.

**Wer zuweisen darf:** Wählen Sie beim Teilen „Jede Person trägt ein und sieht ihre eigenen und die ihr
zugewiesenen Einträge“, dann weisen die Verantwortlichen der App zu. Für eine andere Gruppe, etwa die Disposition,
öffnen Sie **Speicher** auf demselben Weg und haken sie unter **Wer Einträge einer Person zuweisen darf** an. Diese
Gruppe sieht alle Einträge.

**Eine Seite nur für einige.** In den Einstellungen einer Seite lässt **Diese Seite sehen** sie für alle weg, die nicht
zuweisen (oder eintragen) dürfen. Die Vorlage macht das mit „Aufträge zuweisen“. Das hält die App übersichtlich und ist
kein Schutz: Wer lesen und schreiben darf, entscheiden die Rechte der Tabelle, auch bei ausgeblendeter Seite.

Die App braucht eine Aufbewahrungsfrist, weil sie nun festhält, wer was getan hat. Das Bestätigen braucht eine Verbindung.

Hat die App eine Antwort eines Modells verwendet, zeigt Studio vorher, was gespeichert und gesendet wird, und
fragt nach.

## Rechner: Sollwert-Tabellen

Rechner-Apps brauchen eine Tabelle mit Beispielen und erwarteten Ergebnissen („für diese Eingaben
muss das Ergebnis ... sein“). Sie läuft nach jeder Änderung. Bricht eine Änderung ein Ergebnis,
sehen Sie es sofort. Lassen Sie die Tabelle von jemandem prüfen, der die fachliche Regel kennt.

## Regeln

- Keine Passwörter oder Anmeldemasken in Apps. Sie werden blockiert.
- Keine echten personenbezogenen Daten in Beispielen oder Testtabellen, nur erfundene Daten.
- Manche Zwecke sind ganz verboten, zum Beispiel Kolleginnen und Kollegen zu bewerten oder in eine
  Rangfolge zu bringen.
- Apps mit Modell zeigen den Nutzenden automatisch einen Hinweis.

## Verantwortung

Geteilte Apps brauchen eine verantwortliche Person **und** eine Vertretung, beide mit passender
Stufe. Wechseln Sie die Stelle oder verlassen Sie die Organisation, bekommt Ihr Team eine
Übergabeaufgabe. Einmal im Jahr (bei sensiblen Apps zweimal) bestätigen Sie, dass die App noch
gebraucht wird und stimmt.

## Lernen

Die Module für jede Stufe sind kurz (10 bis 30 Minuten) und finden in der Arbeitszeit statt. Siehe
[../../training/curriculum.md](../../training/curriculum.md).
