# Studio und Flow

*English version: [Studio and Flow](../studio-and-flow.md).*

papaia Studio und papaia Flow teilen sich die Arbeit: **Studio hält Seiten und Daten, Flow die Abläufe.** Eine App
erfasst und zeigt Einträge; ein Ablauf entscheidet, wartet, fragt Personen und ruft andere Systeme auf. Keiner kopiert
die Aufzeichnungen des anderen.

## Wer macht was

| | papaia Studio | papaia Flow |
|---|---|---|
| Hält | Apps, ihre Seiten, Tabellen der Apps, Fotos | Abläufe, Läufe, Entscheidungen, Hinweise |
| Entscheidet | wer eine App öffnet und Einträge liest oder ändert (Rechte, Zeilenumfang, Datenklasse) | wer einen Ablauf startet, wer einen Schritt entscheidet, wer einen Lauf sieht |
| Zeigt | Formulare, Listen, den Stand eigener Läufe | Aufgaben, Läufe, den Verlauf eines Laufs |
| Wird eingerichtet von | App-Bauenden (Apps), der Plattformverwaltung (Startziele, vier Augen) | der Verwaltung von Flow (Abläufe, Ordner, Dienstkonten) |

## Wie Daten übergehen

- **Als die Person.** Eine App startet einen Ablauf mit dem Token der Person, die geklickt hat, getauscht für Flow
  ([ADR-0071](../../adr/0071-apps-start-flow-workflows-as-the-person.md)). Flow hält fest, wer den Lauf gestartet hat,
  und wendet seine eigenen Regeln an. Eine Bestätigung, die weitergeht, läuft als die Person, die bestätigt hat
  ([ADR-0113](../../adr/0113-dispatching-orders-with-flow.md)).
- **Nur, was freigegeben ist.** Eine App nennt ein *Startziel*; es legt Ablauf und höchste Datenklasse fest. Zwei
  Personen der Verwaltung geben jedes Ziel frei. Eine App wählt nie eine Adresse oder einen Ablauf.
- **Kennzeichen.** Daten verlassen eine App nur, wenn ihr Kennzeichen zur `max_class` des Ziels passt. Jeder Start trägt
  `X-Papaia-Origin-Label: Studio / <App>`.
- **Einmal.** Jeder Start trägt einen `Idempotency-Key`. Ein übergebener Eintrag startet höchstens einen Lauf, was auch
  scheitert und wer es noch einmal versucht ([ADR-0104](../../adr/0104-entries-handed-over-to-a-process.md)).
- **Fotos bleiben in Studio.** Flow bekommt die Adresse des Eintrags (`/a/<app>/<seite>/<eintrag>`), die kein Recht
  trägt. Wer sie öffnet, meldet sich an und sieht, was die Rechte der App erlauben.
- **Der Weg zurück, als die Person des Laufs.** Ein Ablauf weist einen Eintrag über die Operation `assign_entry` des
  Katalogeintrags `studio.api` zu. Studio nimmt nur das getauschte Token eines Laufs (`azp` `flow-engine`) und prüft
  dieselben Rechte, Zeilenumfänge und Klassenregeln wie in der Konsole. Flow ruft sie als REST mit dem Token der Person,
  der Datenklasse des Laufs und einem Schlüssel je Schritt auf (Flow ADR 0227); `entryLink(link)` zerlegt die Adresse.
- **Schritte in Apps.** Ein Schritt in Flow nennt eine App in `app_ref`; die App zeigt den Schritt und sendet die
  Entscheidung einmal ([ADR-0077](../../adr/0077-apps-serve-flow-steps-and-read-their-own-runs.md)).

```mermaid
flowchart LR
  subgraph Studio
    A[App: Formular, Liste, Seite]
    T[(Tabelle der App)]
  end
  subgraph Flow
    W[Ablauf]
    R[(Lauf)]
  end
  A -- "starten / übergeben (als Person, Kennzeichen, Idempotency-Key)" --> W
  W --> R
  R -- "Stand, Entscheidung, Hinweise (nur eigene Läufe)" --> A
  W -- "assign_entry (als Person des Laufs)" --> T
  W -- "Schritt mit app_ref" --> A
  A --- T
```

## Die Verknüpfungen in beide Richtungen

**In Studio.** Der Abschnitt **Prozesse** in den Einstellungen einer App und auf der Prüfseite zeigt jede Verknüpfung
der App mit Flow. Er folgt aus der Version und wird nie von Hand gepflegt:

| Art | Richtung | Läuft als |
|---|---|---|
| Antrag mit Freigabe (Baustein „Ablauf starten“) | App startet Ablauf | die Person, die sendet |
| Einträge gehen an einen Ablauf (Formular oder Dokument) | App startet Ablauf | die Person, die gespeichert hat |
| Bestätigung geht an einen Ablauf (zugewiesene Einträge) | App startet Ablauf | die Person, die bestätigt hat |
| Liest eigene Anträge zurück (Baustein „Meine Anträge“) | App startet Ablauf | die Person, nur eigene Läufe |
| Ablauf weist Einträge zu (`assign_entry`) | Ablauf nutzt App | die Person, für die der Ablauf läuft (auslösende Person oder Eigentümer) |
| App zeigt einen Schritt eines Ablaufs (`task.complete`) | Ablauf nutzt App | die Person, der der Schritt zugewiesen ist |

Jede Zeile nennt den Ablauf des gültigen Startziels, die Felder, die übergehen (Feld des Ablaufs und die Spalte, die es
bekommt, oder was die Person eingibt), die Datenklasse und einen Link in die Konsole von Flow
(`<flow>/workflows/<name>/versions`). Bei „Ablauf nutzt App“ legt Flow den Ablauf fest; Studio kennt ihn nicht.

Die Seite **Prozesse** (`/processes`) zeigt dasselbe für alle Apps: Verwaltung, Prüfende und Compliance sehen alle,
App-Bauende ihre eigenen. Mit den Filtern nach Richtung und Ablauf sieht man, was eine Änderung an einem Ablauf betrifft.
Läufe und Personen stehen dort nie: nur die Person liest ihre eigenen Läufe (ADR-0092).

**Ihr Ablauf fehlt?** „Ablauf anfragen“ bietet die Abläufe von Flow an, die Sie starten dürfen und die für Apps noch
nicht freigeschaltet sind; die Anfrage wird eine Aufgabe der Plattformverwaltung (ADR-0092). Einen Ablauf, den es noch
nicht gibt, richtet die Verwaltung von Flow ein: beschreiben Sie Eingaben, Ergebnis und Zweck, kopieren Sie den Text und
geben Sie ihn weiter.

**Stand eines Laufs.** Wo ein Eintrag oder Antrag an Flow ging, zeigt die App dieselben Zustände: in Bearbeitung, wartet
auf eine Entscheidung, genehmigt, abgelehnt, abgeschlossen, ohne Ergebnis beendet, und „übergeben“ für Einträge anderer.
Wer einen Lauf gestartet hat, öffnet ihn in Flow unter `<flow>/runs/<id>`; Flow zeigt ihn nur Personen, die ihn sehen dürfen.

**In Flow.** Ein Ablauf nennt Studio über sein Startziel (die App startet ihn), über `app_ref` eines Schritts und über
die Operation `assign_entry` von `studio.api`.
