# Auslesen von Dokumenten einrichten

*English version: [../documents.md](../documents.md).*

Für die Verwaltung. Apps können ein Papier fotografieren oder ein PDF übernehmen, ein Modell die Felder
ausfüllen lassen und auf Hinweise auf Gefahrgut achten. Das ist **aus**, bis ein Backend im Modellkatalog als
bildlesend gekennzeichnet ist. Die Apps funktionieren auch ohne: Sie sagen es, und die Personen füllen die
Felder selbst aus. Die Entscheidung dazu steht in
[ADR-0103](../../adr/0103-documents-read-by-a-model-and-checked-by-rules.md).

## Wohin die Seiten gehen

```
Foto oder PDF ─► Dialog der Plattform macht Bilder ─► Gateway speichert sie für die App ─► Modell ─► Text und Werte ─► Person prüft ─► Eintrag
```

- **Die ganze Seite geht an das gekennzeichnete Backend**, mit jedem Namen und jeder Unterschrift darauf. Ist es
  Ihr eigenes, bleibt sie bei Ihnen. Betreibt es ein Anbieter, geht die Seite an ihn.
- Was das Backend protokolliert oder aufbewahrt, liegt außerhalb von papaia Studio. Prüfen Sie es vorher.
- papaia Studio speichert jede Seite als Foto der App. Weder Seite noch Text werden mitgeschrieben.

## Was Sie brauchen

1. **Ein Modell, das Bilder liest**, hinter einer Adresse, die `POST {base_url}/chat/completions` mit
   Nachrichten der Art `image_url` (JPEG als `data:`-Adresse) und mit `response_format: json_object`
   beantwortet. papaia Studio liefert kein Modell mit.
2. **Einen Eintrag im Katalog von Studio** mit „Das Modell liest Bilder“: *Verwaltung → Datenkatalog → Modelle →
   Modell hinzufügen*. Tragen Sie Adresse, Modellname, Ort des Schlüssels (nie den Schlüssel selbst), Standort und
   höchste Schutzstufe ein. Jemand aus der Verwaltung gibt den Eintrag unter *Regelwerk → Offene
   Änderungen* frei, bei eingeschaltetem Vier-Augen-Prinzip eine zweite Person.

   Dasselbe als Dokument für `papaia-studio admin apply`:

   ```yaml
   apiVersion: papaia-studio/v1
   kind: LlmModel
   metadata: { name: documents }
   spec:
     backends:
       - id: main
         base_url: http://llm-proxy.internal/v1
         model: some-model-that-reads-images
         api_key_ref: env:PAPAIA_STUDIO_SECRET_MODELS
         location: local
         max_class: personal
         images: true
   ```

   In einem Dokument `kind: LlmBackend` gilt `images: true` für jeden Alias darin.
3. **Die passende Klasse.** Auf Lieferscheinen stehen oft Namen. Die Klasse der Tabelle entscheidet, welches
   Backend die Seite lesen darf; eines darunter wird nicht gefragt, und die App sagt, dass sie das nicht darf.
4. **In der papaia-Plattform:** Der Betrieb gibt zuerst einem Modell, das Bilder liest, im Modell-Gateway der
   Plattform den Namen `papaia-documents` und nennt dort die höchste Klasse, die es bekommen darf. Der eigene Schlüssel
   von Studio öffnet nur `papaia-chat`, `papaia-structured` und `papaia-documents`; jeder andere Name wird abgelehnt,
   egal was im Katalog von Studio steht. Im Formular sind Adresse, Schlüssel und Name dann schon eingetragen. Die
   Schritte für den Betrieb nennt die
   [README der Erweiterung](../../../deploy/papaia-addon/README.md#reading-documents-needs-a-model-that-reads-images)
   (englisch).
5. **Platz für lange Antworten.** Das Modell wiederholt den Text aller Seiten.
   `PAPAIA_STUDIO_DOCUMENT_MAX_TOKENS` (Vorgabe 8192) und `PAPAIA_STUDIO_DOCUMENT_TIMEOUT` (Vorgabe 120
   Sekunden) begrenzen das; das Kontextfenster des Modells muss Bilder und Antwort fassen.

## Testen Sie den Eintrag

*Verwaltung → Datenkatalog → Modelle → Testen*, für freigegebene und eingeschaltete Modelle. Das Gateway stellt eine
kurze Frage und zeigt dem Modell danach ein erfundenes Bild, auf demselben Weg wie eine App. Das Ergebnis ist ein
Satz: funktioniert, niemand antwortet, Schlüssel abgelehnt, der Schlüssel öffnet dieses Modell nicht, Modell
unbekannt, nimmt keine Bilder an, antwortet in anderer Form oder hat das Bild nicht gesehen. Es gehen keine Daten von
Ihnen hinaus, weder Schlüssel noch Antwort werden angezeigt, und der Test steht im Audit-Log.

Einen neuen oder geänderten Eintrag können Sie erst testen, wenn er freigegeben ist: Vorher ruft
das Gateway keine Adresse auf das Wort einer einzelnen Person hin auf
([ADR-0110](../../adr/0110-models-set-up-and-tested-in-the-console.md)).

Drei Ergebnisse gehen den Betrieb an: Eine nicht erlaubte Adresse gehört in `PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS`; ein
fehlender Schlüssel gehört in `PAPAIA_STUDIO_SECRET_<NAME>` oder in die Datei `/run/secrets/papaia-studio/<name>` des
Gateways, danach das Gateway neu starten; eine Basisadresse endet meist mit `/v1`, ohne `/chat/completions`.

Der Test sagt, dass das Modell sieht und in der richtigen Form antwortet. **Er sagt nicht, wie gut es liest.**

## Messen Sie das Modell, bevor sich jemand darauf verlässt

papaia Studio kann nicht sagen, wie gut Ihr Modell liest. Im Repository liegen 28 erfundene Lieferscheine,
13 Abfallpapiere und 4 Laborberichte, deutsch und englisch, sauber, schief, dunkel, zerknittert und handschriftlich, mit und ohne Gefahrgut und mit
Fallen:

```sh
make bootstrap
export DOCUMENT_CHECK_KEY=...        # nur, wenn die Adresse einen Schlüssel braucht
uv run --package papaia-studio-gateway python tests/document-check/measure.py \
  --base-url https://models.example.com/v1 --model some-model-that-reads-images --repeat 3
```

Der Bericht nennt getrennt:

| Zeile | Bedeutung |
|---|---|
| misses | Gefahrgut auf dem Schein, und die App sagt „keine Hinweise gefunden“. **Sollte 0 sein** |
| false alarms | Harmloser Schein, und die App sagt „Hinweise gefunden“ oder „möglich“. Zwei Scheine tun das mit Absicht |
| lost asterisks | Abfallschlüssel, deren Stern das Modell weggelassen hat. Die Prüfung bemerkt die meisten, die Person sieht aber einen falschen Schlüssel |
| codes misread | Abfallschlüssel und UN-Nummern mit falscher Ziffer. Daraus kann ein anderer gültiger Schlüssel werden: **Das bemerkt keine Regel** |
| wrongly good | Ein Laborbericht über den erfundenen Grenzwerten, der wegen eines falsch gelesenen Werts gut aussah. **Sollte 0 sein** |
| not readable | Die App gibt kein Ergebnis. Einen Schein der Sammlung kann niemand lesen |
| fields wrong | Werte, die vom Schein abweichen, und wie viele die App selbst kennzeichnet |

Nehmen Sie Scheine aus Ihrem Alltag dazu, bevor Sie entscheiden: Die Sammlung ist klein und erfunden. Messen Sie
neu, wenn sich das Modell ändert.

Zwei offene Modelle, so gemessen (Dezember 2026, llama.cpp auf einem Apple-Rechner, jedes Dokument zweimal). Die
Dokumente sind erfunden; **echte Papiere können schlechter abschneiden**, messen Sie deshalb auch mit eigenen:

| Modell | Gefahrgut übersehen | Gefährlicher Abfall übersehen | Grenzwerte fälschlich gut | Felder richtig | Mittlere Dauer |
|---|---|---|---|---|---|
| Qwen3.5 9B | 0 von 32 | 0 von 16 | 0 von 8 | 372 von 384 | 18 s |
| Qwen3-VL 8B | 0 von 32 | 0 von 16 | 0 von 8 | 323 von 384 | nicht verglichen |

Das absichtlich verwischte Foto konnte keines lesen; die App sagt das, und die Person füllt die Felder selbst aus.
Fehlalarme waren bei beiden gleich: 6 von 22 Lieferscheinen, 2 von 10 Abfallpapieren. Das Backend sollte
Antworten nach einem JSON-Schema (`response_format`) unterstützen, sonst antworten Modelle öfter in einer Form, die
abgelehnt wird.

## Was die Prüfung kann und was nicht

- Sie findet Hinweise im abgeschriebenen Text und in den Feldern: UN-Nummern, Einträge von
  Beförderungspapieren, Klasse, Verpackungsgruppe, Tunnelcode, begrenzte Mengen, Gefahrenhinweise und -wörter
  sowie Artikel aus einer Liste der App.
- **Sie findet nicht, was das Modell ausgelassen hat**, und keine Ware, deren Papiere nichts sagen und die nicht
  auf der Liste steht.
- Die Prüfung auf gefährlichen Abfall arbeitet ebenso mit Abfallschlüsseln und Wörtern wie Asbest oder Teer. Sie
  kennt die Nummern des Europäischen Abfallverzeichnisses, damit ein verlorener Stern auffällt. Wie oft Ihr
  Modell einen verliert, zählt der Bericht oben, auch bei kleinen und verschmierten Sternen.
- Eine falsch gelesene Ziffer kann aus einem gültigen Schlüssel einen anderen machen. Das bemerkt keine Regel,
  sondern nur der Vergleich durch eine Person.
- Sie sagt nie, dass kein Gefahrgut dabei ist. Sie ersetzt weder die vorgeschriebenen Kontrollen noch die dafür
  ausgebildete Person.

## Annahmewege und lange Laborberichte

Eine App kann statt einer einzelnen Ampel nennen, **wohin ein Material darf**: Wer die App baut, legt im Baukasten
Annahmewege an, den besten zuerst (zum Beispiel eigene Verwertung, Verfüllung, eigene Deponie, eine fremde Deponie mit
Preis), jeder mit einem Höchst- oder Mindestwert je Parameter. Die App nennt den ersten Weg, dessen Grenzwerte alle
eingehalten sind, die Werte, an denen die besseren Wege scheitern, und den Preis. Die Entscheidung dahinter steht in
[ADR-0112](../../adr/0112-acceptance-routes-checked-in-order.md).

- **Ein fehlender oder nicht bestätigter Wert hält die Prüfung an.** Das Ergebnis ist „nicht entscheidbar“ mit der
  Liste der fehlenden Werte, bis eine Person sie einträgt oder bestätigt. Ein späterer Weg wird nie genannt, solange ein
  besserer noch passen kann.
- **Einheiten werden verglichen, nie umgerechnet.** Jede Zahl bekommt ein Feld für ihre Einheit. Mehrere Zahlen dürfen
  sich ein Einheitenfeld nur teilen, wenn der Bericht für alle dieselbe Einheit druckt; sonst würde ein Wert in g/kg mit
  einem Grenzwert in mg/kg verglichen.
- **Werte unter der Bestimmungsgrenze** („< 0,1“) sind für die App kein Wert. Bei einem Höchstwert darf die Person die
  Bestimmungsgrenze eintragen und bestätigen; der echte Wert liegt darunter. Ein Mindestwert lässt sich so nicht
  entscheiden.
- **Nichts wird automatisch angenommen.** Das Ergebnis ist ein Vorschlag für eine fachkundige Person, und die Seite
  sagt das.
- Die Vorlage „Annahme mineralischer Abfälle prüfen“ bringt **erfundene Beispielgrenzwerte** mit. Das sind keine
  gesetzlichen Werte. Eine fachkundige Person ersetzt sie durch die Werte Ihrer eigenen Genehmigungen, bevor sich jemand
  auf die App verlässt.
- Ein Auslesen nimmt bis zu 56 Felder: etwa 25 Parameter mit je einem Einheitenfeld, mehr mit geteilten
  Einheitenfeldern. Ein langer Bericht mit mehreren Seiten braucht Platz für die Antwort: Erhöhen Sie
  `PAPAIA_STUDIO_DOCUMENT_MAX_TOKENS`, wenn „Mehr Text, als auf einmal gelesen werden kann“ erscheint.

## Diktierter oder getippter Text

Apps können Felder auch aus einem Satz ausfüllen. Dafür braucht es kein Modell, das Bilder liest. Der Text geht an
ein Backend, das für die höchste Klasse der Tabellen der App zugelassen ist. Diktieren braucht die
Spracherkennung ([sprache.md](sprache.md)).

## Werte mit einer Liste abgleichen

Ein Feld kann mit den Zeilen einer Quelle abgeglichen werden, zum Beispiel mit Kunden und Baustellen aus einer
Datensicht der Warenwirtschaft ([ADR-0114](../../adr/0114-values-matched-against-a-list-and-import-files.md)). Die
Vorlage **Vermerke per Sprache** arbeitet so: Jemand diktiert „Kunde Musterbau, Baustelle Lindenweg, Gerüst bleibt bis
Freitag“, und die App legt den Vermerk unter Kunden-Nr. und Baustellen-Nr. ab.

```json
{ "column": "customer",
  "lookup": { "source": "customers", "labelField": "name", "keyField": "customer_no", "keyColumn": "customer_no" } }
```

- Die Person sieht bis zu fünf Vorschläge und wählt einen aus. **Die App wählt nie selbst**, auch nicht bei genauer
  Übereinstimmung. Ein Wert ohne Auswahl wird so gespeichert, wie er gesagt wurde, seine Schlüsselspalte bleibt leer,
  und die App zeigt, dass er nicht zugeordnet ist.
- `within: {field, column}` beschränkt eine Liste auf die Zeilen einer anderen Auswahl, zum Beispiel die Baustellen
  des gewählten Kunden.
- Die Liste wird mit den Rechten der Person gelesen, wie jede Quelle der App, und ihre Sicht oder Funktion steht im
  Manifest. **Die Zeilen gehen nie an das Modell.**
- Gelesen werden höchstens 2.000 Zeilen. Für eine längere Liste bekommt die App eine Sicht, die sie eingrenzt (zum
  Beispiel nach Niederlassung); die App sagt, wenn nicht jede Zeile vorgeschlagen werden kann.
- Ein Vermerk kann Personen nennen. Die Vorlage hält Vermerke in einer Tabelle der Klasse `personal`; die
  Spracherkennung und das Modell, das die Felder füllt, müssen für diese Klasse freigeschaltet sein.

## Wenn etwas nicht geht

| Was die Personen sehen | Ursache und Abhilfe |
|---|---|
| „Das Modell dieser App kann keine Bilder lesen“ | Kein Backend des Alias hat `images: true`, oder der Alias fehlt |
| „Diese App darf das nicht“ | Die Klasse der Seite liegt über der des Backends oder des Plattformkatalogs |
| „Mehr Text, als auf einmal gelesen werden kann“ | Die Antwort hat die Tokengrenze erreicht: Grenze anheben oder weniger Seiten |
| „Das Dokument konnte nicht gelesen werden“ | Testen Sie zuerst das Modell in der Verwaltung. Das Backend ist ausgefallen, war zu langsam oder hat nicht in der vereinbarten Form geantwortet; die Logzeilen des Gateways nennen die Art des Fehlers ohne Inhalt |
| „Dieses PDF ist mit einem Passwort geschützt“ | Kopie ohne Passwort verwenden oder die Seiten fotografieren |
