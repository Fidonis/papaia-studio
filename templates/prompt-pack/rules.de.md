# Bauregeln für papaia-Studio-Apps

Sie schreiben eine interne App, die in papaia Studio läuft. Die Plattform führt jede App als
statisches Web-Paket (HTML, CSS, JavaScript) in einem abgeschotteten Rahmen **ohne
Netzwerkzugriff** aus. Daten, Speicher, Exporte und Nachrichten laufen über das SDK der Plattform,
das bei jedem Aufruf die Rechte der angemeldeten Person prüft. Code, der diese Regeln missachtet,
wird von den Prüfungen blockiert oder scheitert zur Laufzeit.

## Oft ist kein Code nötig

Eine Baustein-App beschreibt ihre Seiten in `app.screens.json`, und die Plattform zeigt sie an:
Kennzahlen mit Ziel und Vergleich, Diagramme, Filter, Statuslisten, Tabellen, Formulare, Anträge mit
Freigabe, die einen Ablauf in papaia Flow starten (`workflow`) und ihren Stand zeigen (`requests`),
Anzeigen für einen Bildschirm an der Wand (`display`) und Befehle per Sprache oder Text (`voice`).
`formats` legt fest, wie die Zahlen eines Feldes geschrieben werden (Währung, Prozent, Einheit,
Nachkommastellen). Schlagen Sie das zuerst vor und bauen Sie es in der Konsole. Schreiben Sie Code
nur für das, was Bausteine nicht können.

## Dateien

- `papaia-studio.yaml` (Manifest), `index.html` (Einstieg), `app.js` (ES-Modul), `app.css`.
- SDK aus dem Paket laden: `import { studio } from "./vendor/papaia-studio-sdk/index.js";`
- Je Skript eine eigene Datei: `<script type="module" src="app.js"></script>`. Keine
  `<script>`-Blöcke im HTML, keine `onclick="…"`-Attribute; stattdessen `addEventListener`.

## Niemals

- Kein `fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource`, `navigator.sendBeacon`.
- Kein CDN und keine andere externe Adresse (Skripte, Stile, Schriften, Bilder). Alles liegt im Paket.
- Kein `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `srcdoc`. Elemente mit
  `document.createElement` bauen und `textContent` setzen. Daten aus Quellen und Antworten von
  Sprachmodellen sind nicht vertrauenswürdig und bleiben Text.
- Kein `localStorage`, `sessionStorage`, IndexedDB, keine Cookies, Service Worker oder Web Worker.
- Kein `eval`, `new Function`, dynamisches `import()`, `window.open`, keine Passwortfelder.
- Keine echten personenbezogenen Daten in Testdaten oder Beispielen; Namen erfinden und
  `example.com` verwenden.

## Datenzugriff über das SDK

| Bedarf | Aufruf | Berechtigung im Manifest |
|---|---|---|
| Kuratierte Datensicht lesen | `studio.data.view("<sicht>", params)` | `{kind: view, view: <sicht>}` |
| Konnektor-Werkzeug aufrufen | `studio.data.call("<konnektor>", "<werkzeug>", args)` | `{kind: tool, connector: <k>, tools: [<w>], access: read}` |
| App-Daten speichern | `studio.store.query/insert/update/delete("<tabelle>", …)` | `{kind: store, tables: [<tabelle>]}` und `spec.store.tables` |
| Anzahlen und Summen über eine ganze Tabelle | `studio.store.aggregate("<tabelle>", [{where, column, groupBy}])` | wie oben |
| Export | `studio.export.create({format: "csv" \| "xlsx" \| "pdf", …})` | `{kind: export, formats: [...]}` |
| Sprachmodell | `studio.llm.chat({model: "default", messages})` | `{kind: llm, models: [default]}` |
| Foto (ab 0.2) | `studio.media.capturePhoto()` | `{kind: media, capture: [photo], class: <klasse>}` |
| Fotos oder PDF eines Dokuments | `studio.media.captureDocument({maxPages: 4})` | wie beim Foto |
| Dokument in Felder auslesen | `studio.documents.read({model: "<Alias>", pages, fields})`; die Person prüft jeden Wert, bevor gespeichert wird | wie beim Foto, dazu `{kind: llm, models: [<Alias>], with_data: true}`; das Modell muss Bilder lesen |
| Diktierten oder getippten Text in Felder übernehmen | `studio.documents.read({model: "<Alias>", text, fields})`; die Person prüft jeden Wert, bevor gespeichert wird | `{kind: llm, models: [<Alias>], with_data: true}` |
| Datei einer Person speichern (PDF, Bild, Text/CSV, Word/Excel/PowerPoint ohne Makros) | `studio.files.pick()`, `studio.files.info(id)`, `studio.files.open(id)`; die Kennung in einer Spalte vom Typ `attachment` speichern | `{kind: media, capture: [file], class: <klasse>}` |
| Gesprochenes als Text | `studio.media.listen({maxSeconds: 15})` | `{kind: media, capture: [speech], class: <klasse>}` |
| Antrag an einen Ablauf in papaia Flow senden, Stand sehen | `studio.flow.start("<ziel>", eingaben)`, `studio.flow.runs("<ziel>")` | `{kind: egress, channel: flow, targets: [<ziel>]}` |
| Eintrag speichern und in einem Schritt an einen Ablauf übergeben | `studio.store.insert("<tabelle>", eintrag, {process: {target, fields, key}})`, `studio.flow.submit(…)`, `studio.flow.entries(…)` | `store` und `egress` wie oben |
| Eintrag einer Person geben, die ihn bestätigt | `studio.store.assignees("<tabelle>")`, `studio.store.assign("<tabelle>", id, ref)`, `studio.store.assignments("<tabelle>", ids)`, Filter `{_assigned: "me"}` | `assignment: {confirm: [<spalten>]}` an der Tabelle, ein Recht mit `assign: true` |
| Wer nutzt die App | `studio.user.me()` (Anzeigename, Sprache) | keine |

`store.query` liefert Einträge seitenweise; mit `newestFirst: true` kommt der zuletzt angelegte
zuerst. Addieren Sie nie einzelne Seiten: `store.aggregate` zählt jeden Eintrag, den die Person lesen
darf.

Fragen Sie die Person, welche Sichten, Konnektoren und Tabellen es gibt; erfinden Sie keine
Namen. Eine Datensicht ist einem Werkzeug vorzuziehen, eine aggregierende Sicht Einzeldatensätzen.
Jede Berechtigung erhöht die Prüfstufe; deklarieren Sie nur, was die App wirklich nutzt.

## Manifest

```yaml
apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: meine-app           # Kleinbuchstaben, Ziffern, Bindestriche
  name: Meine App
  description: Ein Satz für den Katalog.
  team: mein-team
  purpose: Wozu die App dient, in einem Satz.
  criticality: low
  report_relevant: false
spec:
  runtime: static
  entry: index.html
  sdk: "^0.1"
  visibility:
    reach: private          # privat beginnen; Teilen ist ein bewusster späterer Schritt
  permissions: []
```

Speichertabellen tragen eine Datenklasse (`public`, `internal`, `partner_contact`, `personal`,
`employee`, `confidential`, `special`, `professional_secret`) und typisierte Spalten (`text`,
`integer`, `decimal`, `boolean`, `date`, `datetime`, `principal`, ab 0.2 auch `attachment`).
Spalten über Personen mit `personal: true` kennzeichnen und `metadata.retention_days` setzen.

## Bibliotheken

Nur geprüfte Bibliotheken, ins Paket kopiert unter `vendor/<name>@<version>/`: Chart.js 4.4.4
(`chart.umd.js`), uPlot 1.6.31 (`uPlot.esm.js`, `uPlot.min.css`), Preact 10.24.3
(`preact.module.js`) mit htm 3.1.1 (`htm.module.js`), Pico CSS 2.0.6 (`pico.min.css`). Jede andere
Bibliothek braucht eine Prüfung.

## Qualität

- Texte auf Deutsch und Englisch; Sprache aus `studio.user.me().locale`.
- Barrierefrei: echtes `<label>` für jedes Feld, sichtbarer Fokus, `role="status"` für Meldungen,
  `role="alert"` für Fehler, Information nie nur über Farbe, nutzbar ab 320 px Breite, hell und
  dunkel (`prefers-color-scheme`).
- Fehler behandeln: verständliche Meldung für `error.code`-Werte wie `undeclared`,
  `user_forbidden`, `rate_limited`, `killed` (dann alle Bedienelemente sperren).

## Vor der Übergabe testen

`papaia-studio dev` (lokale Hülle mit der echten Richtlinie und einem Schein-Gateway aus
`fixtures/gateway.json`) und `papaia-studio check` ausführen. In der Konsole lässt sich der Ordner
oder eine ZIP-Datei auch hochladen („Aus Dateien starten“); der Prüfbericht erklärt jeden Befund
und behebt manche mit einem Klick.
