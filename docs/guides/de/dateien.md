# Dateien in Apps

Eine App kann Dateien aufbewahren, die Personen auswählen: einen Lieferschein als PDF, ein Angebot als
Word-Dokument, eine Preisliste als Tabelle, eine CSV-Datei aus einem anderen System. Die Plattform
prüft jede Datei, bevor sie gespeichert wird, und gibt sie nur als Download heraus. Entscheidung und
Grenzen stehen in [ADR-0117](../../adr/0117-file-attachments-checked-by-content-and-scanned.md)
(Englisch). Englisch: [files.md](../files.md).

## Im Baukasten

Fügen Sie einer Tabelle ein Feld vom Typ **Datei** hinzu. Wo ein Formular das Feld zeigt, wählt man
eine Datei; Listen und Einträge zeigen Name, Größe und Stand, und nach der Prüfung **Herunterladen**.
Der Baukasten ergänzt die Berechtigung `{kind: media, capture: [file], class}` mit der Klasse der
Tabelle. Ein Datei-Feld lässt sich nicht an einen Ablauf übergeben, nicht als Dokument-Feld nutzen und
nicht aus einer Import-Datei füllen; geben Sie dem Ablauf stattdessen **Link zum Eintrag**.

## Im Code

```ts
const file = await studio.files.pick();          // der eigene Dialog der Plattform
await studio.store.insert("belege", { beleg: file.attachmentId, notiz });

const info = await studio.files.info(file.attachmentId);   // Stand nach der Prüfung
await studio.files.open(file.attachmentId);                // der Browser lädt sie herunter
```

- Das Manifest braucht `{kind: media, capture: [file], class: <klasse>}`, die Spalte den Typ
  `attachment`.
- `pick()` liefert `{attachmentId, name, bytes, mime, status}`. Abbrechen ist `MediaCancelledError`,
  ein normaler Ausgang.
- `status` ist `pending`, solange ein Virenscanner die Datei liest, danach `clean`. Nur geprüfte
  Dateien lassen sich öffnen oder an eine Mail hängen.
- Zeigen Sie eine Datei nie in der App an. `files.open` lässt die Oberfläche sie herunterladen; die App
  erfährt nur Name, Größe und Art.

## Was die Plattform annimmt

Die Art bestimmt der Inhalt, nie der Name:

| Art | Angenommen | Abgelehnt |
|---|---|---|
| PDF | Dokumente ohne aktive Inhalte | JavaScript, Startaktionen, eingebettete Dateien, Multimedia, XFA- und Sendeformulare, Kennwortschutz |
| Bilder | PNG, JPEG, WebP; neu gespeichert ohne Standort, Kameradaten und Kommentare | GIF, BMP, TIFF, SVG, sehr große Bilder |
| Text | Text und CSV (UTF-8 oder Windows-1252; gespeichert als UTF-8) | HTML, XML, Skripte, binäre Inhalte |
| Office | Word (`.docx`), Excel (`.xlsx`), PowerPoint (`.pptx`) | Makros (`.docm`, `.xlsm`, …), ActiveX, eingebettete Objekte außer Office-Dokumenten, Vorlagen und Verknüpfungen aus dem Netz, DDE, Kennwortschutz, alte `.doc`/`.xls`/`.ppt` |

Archive mit Tricks (sehr viele Einträge, sehr starke Kompression, seltsame Namen) werden abgelehnt.
Die größte Datei hat 20 MB, sofern die Verwaltung keine andere Grenze setzt. Eine Ablehnung nennt den
Grund, und der Dialog bleibt offen, damit man eine andere Datei wählen kann.

## Virenscanner

Richtet die Verwaltung einen Virenscanner ein, wird jede Datei vor dem Speichern geprüft. Eine Datei
mit Fund wird abgelehnt und nicht gespeichert, und die Verwaltung sieht ein Sicherheitsereignis.
Antwortet der Scanner nicht, nimmt die Plattform keine Dateien an, bis er wieder antwortet. Mit dem
Sicherheitsprofil `kritis` nimmt sie Dateien nur mit Scanner an. Das Sicherheitsblatt der App sagt, ob
ein Scanner eingerichtet ist.

## Speicherplatz

Fotos und Dateien zählen zum Speicherplatz der App (1 GB je App, sofern die Verwaltung nichts anderes
festlegt, [ADR-0118](../../adr/0118-storage-budgets-per-app.md), Englisch). Eine volle App lehnt neue
Dateien mit `quota_exceeded` (`storage_quota_exceeded`) ab; der Dialog sagt es und bleibt offen.

## Rechte, Aufbewahrung und Löschen

Eine Datei gehört zum Eintrag, der sie hält: Wer den Eintrag lesen darf, darf die Datei lesen, mit der
Klasse der Berechtigung oder höher. Wird der Eintrag gelöscht, wird die Datei gelöscht; die
Aufbewahrungsfrist entfernt beide. Gewählte, aber nie in einem Eintrag gespeicherte Dateien werden nach
einem Tag entfernt.

## Was die Prüfung nicht erkennt

Die Prüfung lehnt aktive Inhalte ab; was eine erlaubte Datei aussagt, beurteilt sie nicht. Ein PDF
kann trotzdem einen Phishing-Link enthalten, eine CSV-Datei eine Formel, die eine Tabellenkalkulation
beim Öffnen ausführt, ein Leseprogramm kann einen Fehler haben, und neue Schadsoftware hat noch keine
Signatur. Gehen Sie mit Dateien von anderen mit der üblichen Sorgfalt um, und halten Sie den Schutz
Ihrer Geräte aktuell.
