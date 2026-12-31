# App-Kataloge

Über einen App-Katalog kommen fertige Apps in eine Studio-Installation. Studio zeigt einen Katalog
erst, wenn seine Signatur mit einem eingetragenen Schlüssel des Herausgebers geprüft ist und jede
App zu ihrer Prüfsumme passt. Entscheidung und Grenzen stehen in
[ADR-0120](../../adr/0120-signed-remote-app-catalogs-fetched-by-the-gateway.md) (Englisch).
Englisch: [app-catalogs.md](../app-catalogs.md).

## Für die Verwaltung

Verwaltung → App-Kataloge. Der Katalog „Fidonis Mikro-Apps“ gehört zu Studio und gilt über das
Image als geprüft. Weitere App-Kataloge tragen Sie mit **Neuer App-Katalog** ein:

- **Herausgeber** und **Öffentliche Schlüssel** (Ed25519, base64, je Zeile einer, optional mit
  letztem gültigen Tag). Lassen Sie sich den Schlüssel auf einem zweiten Weg bestätigen und
  vergleichen Sie die Schlüssel-ID.
- **Adresse** der `index.json` (nur https). Leer, wenn Sie den Katalog nur als Datei einspielen.
- **Lizenzschlüssel** (optional): ein Verweis auf ein Geheimnis des Gateways (`env:` oder `file:`).
  Studio sendet ihn nur an diese Adresse.
- **Adresse im internen Netz erlauben** nur für einen eigenen Katalogserver im Firmennetz.

Jede Änderung, auch ein neuer oder entfernter Schlüssel, wird erst nach einer Freigabe wirksam, bei
eingeschaltetem Vier-Augen-Prinzip durch eine zweite Person.

Unter **Geprüfter Stand** sehen Sie je Katalog, wer ihn signiert hat, welcher Stand gilt und ob der
letzte Abruf geklappt hat. Studio ruft jeden Katalog alle sechs Stunden ab, nach einem Fehler alle
30 Minuten; **Jetzt abrufen** holt ihn beim nächsten Lauf. Schlägt ein Abruf fehl, bleibt der letzte
geprüfte Stand sichtbar, und der Grund steht daneben. Ein älterer Stand als der geltende wird
abgelehnt.

Ohne Verbindung zur Adresse spielen Sie die Katalogdatei des Herausgebers mit **Katalogdatei
einspielen** ein. Dafür ist eine frische Anmeldung nötig. Die Datei durchläuft dieselben Prüfungen.

Auf „Fertige Apps“ steht bei jedem Katalog „Signiert von …, geprüft“ oder „Mitgeliefert mit Studio,
durch das Image geprüft“, auf jeder Karte die Lizenz und der Kontakt des Anbieters. Eine übernommene
App ist ein privater Entwurf und durchläuft alle Prüfungen und die Freigabe wie jede hochgeladene App.

## Für Herausgeber: einen Katalog bereitstellen

Ein Katalog ist ein Verzeichnis mit `index.json`, `index.json.sig` und `bundles/`. Das Format der
`index.json` und alle Grenzen stehen in [app-catalogs.md](../app-catalogs.md). Wichtig: `serial`
muss mit jedem neuen Stand steigen.

```sh
alias catalog='uv run --package papaia-studio-core python templates/scripts/app_catalog_publish.py'

# einmal: Schlüsselpaar. Der private Schlüssel gehört in kein Repository.
catalog keygen --private-key ~/keys/katalog.pem

# je neuem Stand
catalog index  ./katalog --bump-serial
catalog sign   ./katalog --private-key ~/keys/katalog.pem
catalog verify ./katalog --public-key <base64>

# für Installationen ohne Verbindung: eine signierte Datei
catalog pack   ./katalog --out katalog-7.zip
```

Laden Sie `index.json`, `index.json.sig` und `bundles/` unverändert unter einer https-Adresse hoch.
Weiterleitungen folgt Studio nicht. Gelangt ein privater Schlüssel in falsche Hände, bitten Sie die
Kunden, den öffentlichen Schlüssel zu entfernen: Alles, was damit signiert ist, verschwindet sofort.
