# Studio installieren und aktualisieren

Für Personen, die eine papAIa-Installation betreiben. Studio läuft als Erweiterung
`papaia-studio` eines papAIa-Kerns ab Version 1.14.0. Die englische Fassung mit denselben
Schritten steht in [docs/operations/upgrades.md](../../operations/upgrades.md).

## Neu installieren

```bash
tools/papaia-ctl addon install papaia-studio --path=<Studio-Checkout>/deploy/papaia-addon --accept-unlisted-images
```

Die Stückliste des Kerns nennt die Images von Studio noch nicht. Ohne die Option nennt der Befehl sie mit ihren
Digests und installiert nichts; mit ihr nimmt er genau diese Digests für Studio an. Vergleichen Sie sie vorher mit
den Versionshinweisen.

Der Befehl fragt die Werte aus `papaia-app.yaml` ab, erzeugt Passwörter, Tokens und die sechs
Schlüssel und legt die Realm-Clients und die beiden Proxy-Hosts `studio` und `apps` an. Er startet
Studio nicht. Drei Schritte bleiben; die Befehle dazu stehen in der
[README der Erweiterung](../../../deploy/papaia-addon/README.md#installation-via-papaia-ctl) (englisch):

1. **Schlüssel sichern.** Bewahren Sie die `.env` der Erweiterung sicher auf
   (`addons/papaia-studio/.env` im Konfigurationsverzeichnis): Ohne die sechs Schlüssel
   (`PAPAIA_STUDIO_*_COOKIE_SECRET`) sind gespeicherte Daten, Pseudonyme und Audit-Log nicht mehr
   lesbar. Eigene Schlüssel tragen Sie nur vor dem ersten Start ein, in `PAPAIA_STUDIO_*_KEY`.
   Installationen aus der Zeit vor 0.3 behalten ihre Schlüssel dort; leeren oder ändern Sie sie nie.
2. **Zertifikate, wenn `papaia-ctl` nicht als root läuft:** einmal `sudo tools/papaia-ctl pki renew`
   ([Gründe, und die Befehle für Kern 1.14.0](../../../deploy/papaia-addon/README.md#images-and-certificates)).
3. **Starten:** `tools/papaia-ctl addon start papaia-studio`.

Vor dem
ersten Start der Steuerung legt der Einmal-Dienst `papaia-studio-migrate` das
Datenbankschema an; das Gateway legt sein Schema beim eigenen Start an.

Ein zweiter Aufruf ändert nichts: vorhandene Werte bleiben, es entstehen keine neuen
Geheimnisse, und beide Schemata sind schon auf dem neuesten Stand.

## Aktualisieren

Kern und Module werden mit dem gestuften Upgrade des Kerns aktualisiert:

```bash
tools/papaia-ctl upgrade --version=<Kernversion> \
  --addon-path=papaia-data=<neuer Data-Checkout>/deploy/papaia-addon \
  --addon-path=papaia-studio=<neuer Studio-Checkout>/deploy/papaia-addon -y
```

Der Kern legt den Wiederherstellungspunkt R0 an, schaltet die Schreibsperre ein, aktualisiert
sich selbst und dann die Module in der Reihenfolge Me, Data, Studio, Flow, Assistant. Studio
nennt Data als optionale Voraussetzung; auch mit `--stage=` lässt sich Studio daher nicht vor
Data aktualisieren.

Beim Start führen Steuerung und Gateway ihre Migrationen aus: alle ausstehenden in **einer**
Transaktion, gesperrt gegen einen gleichzeitigen zweiten Start. Migrationen laufen nur
vorwärts; die einer ausgelieferten Version werden nie nachträglich geändert. Bestehende Apps,
Versionen, App-Daten und die Spur bleiben unverändert, die Hash-Kette der Spur bleibt gültig.
Ein zweiter Start ändert nichts.

### Vor der Aktualisierung auf 0.3

- **Rolle `reviewer`:** Wer sie im papaia-Realm trägt, darf danach Freigaben aller Teams erteilen.
  Träger vorher prüfen; vergeben wird künftig `studio-reviewer`.
- **Chat-Programme:** Eingetragene Programme wirken jetzt. Liste unter *Verwaltung › Einstellungen ›
  Chat-Programme* durchsehen und abschalten, was sich nicht verbinden soll. Mit der Voreinstellung `large`
  enden bestehende Verbindungen, weil ihr Schalter dafür aus ist und jetzt durchgesetzt wird.
- **Ablehnungen:** Die Person liest den Grund, den die Datenschutzstelle bei einer Ablehnung angibt. Früher
  abgelehnte Anträge zeigen keinen Grund.
- **Löschanträge von vorher** erfassen gestartete Abläufe, Favoriten und zuletzt genutzte Apps nicht. Dafür
  einen neuen Antrag anlegen.
- **Profil `kritis`:** `PAPAIA_STUDIO_FLOW_URL` und `PAPAIA_STUDIO_DATA_URL` brauchen `https`, sonst startet
  das Gateway nicht.

Anmeldungen, eingerichtete Terminals, laufende Apps, Entwürfe und offene Prüfungen gelten weiter. Die
vollständige Liste steht in
[docs/operations/upgrades.md](../../operations/upgrades.md#before-the-upgrade-to-03).

## Wenn eine Migration scheitert

Die Transaktion wird zurückgerollt; die Datenbank bleibt auf dem Stand vor dem Start. Der
Dienst startet nicht, endet mit Ausgang 3 und nennt in einer Zeile die Migration, den Grund und
den Stand der Datenbank, zum Beispiel:

```text
papaia-studio-control-plane: start refused: migration 0022 (...) failed: <Grund>; the database is still at revision 0021
```

Das Upgrade des Kerns hält in der Stufe `studio` an, die Schreibsperre bleibt an. Der Rückweg ist
der, den der Kern ausgibt:

```bash
tools/papaia-ctl rollback -y
```

Schrittweise: `git checkout` des vorigen Kern-Tags,
`tools/papaia-ctl restore --restore-point=R0`, `tools/papaia-ctl upgrade --release-lock -y`.
Danach läuft Studio in der vorigen Version mit den Daten von R0.

## Herausnehmen und zurückholen

Studio hält seinen Bestand nur in den benannten Volumes `papaia-studio-pgdata`,
`papaia-studio-bundles`, `papaia-studio-git` und `papaia-studio-sts-keys`. Die Geheimnisse
(Datenbankpasswörter, Daten-, Sitzungs- und Spurschlüssel) liegen in der Konfiguration des
Kerns unter `addons/papaia-studio/.env`. Die Datenbankrollen erhalten ihr Passwort beim ersten
Anlegen des Volumes; verschlüsselte Felder lassen sich nur mit denselben Schlüsseln lesen.

| Befehl | Wirkung |
|---|---|
| `tools/papaia-ctl addon remove papaia-studio` | Studio aus; Volumes und Geheimnisse bleiben. `addon install papaia-studio` holt Studio mit allen Apps und Daten zurück. |
| `tools/papaia-ctl addon uninstall papaia-studio` | Entfernt Container, Netze, Proxy-Hosts, Realm-Clients und die Konfiguration. Die Volumes bleiben, eine neue Installation erzeugt aber neue Geheimnisse, die sie nicht öffnen. Soll Studio zurückkommen, `remove` verwenden. |
| `tools/papaia-ctl addon uninstall papaia-studio --purge-data` | Entfernt zusätzlich die Volumes. |
