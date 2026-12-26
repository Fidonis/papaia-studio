# Prüfen und freigeben

*English version: [../reviewer.md](../reviewer.md).*

Diese Anleitung ist für alle, die Apps prüfen oder etwas freigeben und bestätigen:
Teamverantwortliche und Ansprechpersonen der Teams, Datenverantwortliche, Datenschutz, Informationssicherheit,
Betriebsrat und Verwaltung. Die Regeln dahinter stehen in der
[Prüfmatrix](../../governance/review-matrix.md).

## Meine Aufgaben

**Meine Aufgaben** sammelt alles, was auf Ihre Entscheidung wartet:

| Art | Was zu tun ist |
|---|---|
| Prüfung | Eine Prüfung, die Sie unter einer eigenen Rolle entscheiden dürfen oder übernommen haben |
| Vertretung | Eine überfällige Prüfung der Person, die Sie gerade vertreten |
| Not-Aus | Eine Abschaltung, die Sie bestätigen |
| Regelwerk, Konfiguration, Erscheinungsbild, Datenkatalog | Ein Vorschlag, den Sie freigeben oder ablehnen |
| Funktionsänderung | Eine Lockerung des Schutzes einer Funktion, die eine Datenverantwortliche Stelle bestätigt |
| Datenschutzanfrage | Eine Auskunft oder Löschung, die Sie freigeben, oder eine Berichtigung, die Sie bearbeiten |
| Freischaltung | Eine Anbindung oder ein Ablauf, den jemand in Apps nutzen möchte |
| Neu zuordnen | Nur Verwaltung: eine Prüfung oder eine Freigaberegel, für die niemand mehr entscheiden kann |

Die Zahl neben dem Menüpunkt zeigt, wie viele Aufgaben offen sind. Was Sie selbst angestoßen haben,
steht nur in Ihrer Liste, wenn das Vier-Augen-Prinzip der Plattform aus ist. Entschieden wird nicht in der Liste, sondern auf der verlinkten Seite,
wo alle Angaben stehen und Sie eine Begründung geben. Bei Datenschutzanfragen nennt die Liste
keinen Namen; den sehen Sie erst auf der Datenschutzseite.

Ist das Modul **Flow** verbunden, zeigt ein zweiter Abschnitt Ihre Aufgaben dort. Sie
öffnen sich in Flow (neuer Tab) und werden auch dort entschieden. Antwortet Flow gerade nicht,
steht dort „Flow ist gerade nicht erreichbar“; Ihre Studio-Aufgaben sind davon nicht betroffen.

## Wo Sie Ihre Prüfungen finden

Der Menüpunkt **Prüfungen** erscheint, sobald Sie eine Prüfrolle haben (Team-Prüfung,
Datenverantwortung, Informationssicherheit, Datenschutz, Betriebsrat), als Ansprechperson des Teams
Qualifikation Q4 haben oder in den Freigaberegeln stehen, namentlich oder über eine Gruppe. Lesende Rollen (Revision, Datenschutz lesend, Betriebsrat lesend) sehen die
Liste ebenfalls, entscheiden aber nicht.

Die Liste zeigt pro Prüfung:

| Spalte | Bedeutung |
|---|---|
| App | Name, darunter Version, Team und Art der Prüfung. So unterscheiden Sie Apps mit gleichem Namen |
| Angefragt von | Wer die Freigabe beantragt hat |
| Datenklasse | Die höchste Datenklasse, mit der die Version arbeitet |
| Stufe, Frist | Risikostufe und bis wann entschieden sein muss. Überfällige stehen oben |
| Freigaben | Wie viele der nötigen Freigaben schon erteilt sind |

Sie können nach App, Team oder Person suchen und nach Stufe, Art und Frist filtern. Die Filter stehen
in der Adresse; Sie können eine gefilterte Liste als Lesezeichen speichern oder weitergeben.

**Mehrere übernehmen:** Markieren Sie Zeilen und wählen Sie „Prüfungen übernehmen“. Übernommen wird
nur, was Sie unter einer eigenen Rolle entscheiden dürfen; der Rest wird übersprungen. Entschieden
wird immer einzeln, weil jede Entscheidung eine eigene Begründung braucht.

Die Reiter **Freigegeben**, **Abgelehnt** und **Zurückgegeben** zeigen abgeschlossene Prüfungen mit
dem Datum des Abschlusses.

## Die Prüfseite

Oben steht **Worum es geht**: wer angefragt hat, Team, Version, Zweck, Datenklasse und wer die App
nutzen kann. Darunter folgen die Risikobewertung der Plattform, **Was sich ändert** (Berechtigungen
in Worten, der technische Name daneben), die automatischen Prüfungen (Hinweise sind eingeklappt,
Warnungen und Blocker sichtbar), die bisherigen Entscheidungen mit Namen und die
**Code-Änderungen**.

Unter „Was sich ändert“ steht auch, wenn eine Tabelle, ein Feld, ein Wert oder ein Schritt eine **andere
Bezeichnung** bekommt. Die Rückfrage von Studio verwendet diese Wörter. Sagen sie noch, was gespeichert
wird? Achten Sie auf zwei Felder mit derselben Bezeichnung und auf vertauschte Bezeichnungen. **Werte für eine
Anbindung oder einen Ablauf** sagt, welche Werte einer Zeile, feste oder eingegebene Werte eine Funktion oder ein Ablauf bekommt.

Die Code-Änderungen zeigen **alles, was sich seit der letzten Version geändert hat, die eine Prüfung
freigegeben hat**; die Seite nennt diese Version. Versionen, die dazwischen ohne Prüfung live gingen, sind
enthalten. Wurde noch keine Version der App in einer Prüfung freigegeben, sehen Sie den ganzen Inhalt.
Sie sehen sie, solange die Prüfung offen ist und Sie sie entscheiden können. Eine
Vorschau der App gibt es bei nachträglichen Prüfungen und Stichproben („App öffnen“); vor der
Freigabe läuft die Version noch nicht.

## Entscheiden

Unter **Ich entscheide als** stehen nur die Rollen, die Sie selbst haben (oder die Ihnen für diese
Prüfung übertragen wurden). Hat eine Prüfung keine Ihrer Rollen mehr offen, steht dort, auf wen sie
noch wartet. Der Knopf zum Übernehmen nennt die Rolle, zum Beispiel „Als Datenverantwortliche Stelle
übernehmen“.

| Entscheidung | Wirkung |
|---|---|
| **Freigeben** | Ihre Rolle ist erledigt. Haben alle nötigen Rollen freigegeben, geht die Version live |
| **Änderungen anfordern** | Nur vor der Freigabe. Die Version geht mit Ihrem Kommentar zurück und wird nicht freigegeben. Das ist keine Ablehnung: Eine neue Version wird neu geprüft |
| **Ablehnen** | Die Version wird nicht freigegeben. Bei einer nachträglichen Prüfung wird die laufende App eingefroren |

Jede Entscheidung braucht eine Begründung. Sie steht bei der Prüfung; das Audit-Log hält nur die
Entscheidung fest. Lehnen Sie ab oder fordern Sie Änderungen an, lesen die Verantwortlichen der App Ihre
Begründung bei der Version, ohne Ihren Namen. Ob Sie freigeben dürfen, was
Sie selbst beantragt oder geschrieben haben, regelt das Vier-Augen-Prinzip der Plattform (nächster
Abschnitt).

## Wer freigeben darf

Jede nötige Freigabe nennt, wer sie erteilen darf, zum Beispiel „Pia Maier, Qualität oder Informationssicherheit“.
Es genügt eine dieser Personen. Stehen zwei Freigaben auf der Seite, braucht es zwei Entscheidungen.

- Es zählt, ob Sie im Moment der Entscheidung dazugehören. Hat sich Ihre Gruppe geändert, melden Sie sich neu an.
- Eine Übertragung an eine andere Person gilt nur, solange Sie selbst dazugehören. Ändern sich danach Ihre Gruppen,
  melden Sie sich neu an und übertragen noch einmal. An jemanden, der an der Version
  mitgearbeitet hat, können Sie nicht übertragen.
- **Selbst freigegeben** heißt: Die Person, die die Version gebaut hat, hat sie auch freigegeben. Das geht nur, wenn
  das Vier-Augen-Prinzip der Plattform aus ist.
- Kann niemand mehr entscheiden, etwa weil eine Gruppe gelöscht wurde, ändert die Verwaltung die Regel und wählt auf
  der Prüfseite **Neu zuordnen**. Sie nennt einen Grund; bereits erteilte Freigaben zählen dann nicht mehr.
- Läuft inzwischen eine andere Version, ersetzt Ihre Freigabe sie nicht. Die Verantwortlichen der App bekommen Bescheid und
  schalten die freigegebene Version bei Bedarf frei.
- Nach einer Ablehnung wird jede neue Version erst geprüft und dann genutzt, bis eine freigegeben ist.

## Festlegen, wer freigibt (Verwaltung)

Unter **Verwaltung › Freigaben** legt die Verwaltung fest, wer zustimmen muss, bevor andere eine App nutzen. Solange dort
nichts gespeichert ist, gilt das Profil der Organisation; die Seite zeigt, was es vorgibt.

1. **Schnell anfangen:** „Einfach“ (Apps für ein Team sind sofort nutzbar, bei persönlichen oder vertraulichen Daten
   stimmt jemand zu) oder „Ausgewogen“ (bei beiden stimmt vorher jemand zu). Das füllt nur das Formular aus.
2. **Wer gibt frei?** Suchen Sie Personen, Gruppen oder Rollen. Eine davon genügt; tragen Sie eine Vertretung mit ein.
   Mit **Zweite Freigabe hinzufügen** sind zwei Zustimmungen nötig.
3. **Sofort nutzbar, danach prüfen:** Geben Sie an, wie viele Arbeitstage Zeit ist und was danach geschieht.
4. **Zusätzliche Freigaben** verlangen eine weitere Zustimmung für eine Anbindung, eine Datenquelle, ein Ziel oder ein Team.
5. **Änderung ansehen und speichern** zeigt in Sätzen, was sich ändert. Es gilt ab der nächsten Version einer App. Ist das
   Vier-Augen-Prinzip der Plattform an, bestätigt eine zweite Person aus der Verwaltung.

Laufende Apps laufen nach einer Änderung weiter. Eine Version, die noch nicht läuft oder durch Zurückrollen wiederkommt, wird
an den heutigen Regeln gemessen: Verlangen sie mehr, als die Version hat, wird erst eine Prüfung angefragt, und die laufende
Version bleibt. Eine Gruppe, aus der noch niemand angemeldet war, zählt beim Teilen als groß.

Harmlose Apps brauchen nie eine Freigabe. Bei besonders geschützten Daten stimmen immer zwei Personen zu. Beides lässt sich
nicht ändern. „Noch niemand aus dieser Gruppe war angemeldet“ heißt: Studio kennt die Mitglieder erst nach ihrer ersten Anmeldung.

## Rechte an den Einträgen prüfen

**Was sich ändert** nennt je Tabelle, wer lesen, anlegen, ändern und löschen darf und ob das für alle
Einträge gilt oder nur für die eigenen. „Alle, die die App öffnen dürfen“ richtet sich nach dem
Nutzerkreis: Müssen wirklich alle sämtliche Einträge sehen? Der Hinweis, dass nur die Verantwortlichen
eine Tabelle erreichen, bedeutet: Die anderen können diesen Teil der App nicht nutzen.

## Datenschutzanfragen bearbeiten

Die Datenschutzkoordination findet Anfragen unter **Datenschutz**. Jede offene Anfrage nennt, bis wann
die Person eine Antwort haben muss: einen Kalendermonat nach dem Eingang. Danach gilt sie als
überfällig, auch in den Aufgabenlisten der anderen Module.

- **Auskunft und Löschung** brauchen eine Freigabe, bei eingeschaltetem Vier-Augen-Prinzip von einer zweiten Person. Suchen Sie am besten mit der Kennung der Person
  aus dem Identitätsanbieter (sub). Steht an der Anfrage **Person nicht erkannt**, sind gestartete Abläufe,
  Favoriten und zuletzt genutzte Apps nicht erfasst: Legen Sie eine neue Anfrage mit dieser Kennung an, bevor
  jemand bestätigt.
- **Berichtigung**: Die Seite nennt die Person und zeigt ihre Beschreibung. Lassen Sie den Eintrag in
  der App berichtigen und wählen Sie dann **Als erledigt schließen** oder **Mit Grund ablehnen**. Die Person
  liest den Grund unter **Meine Daten**; im Audit-Log steht nur, dass es einen gab. Eine Berichtigung startet keine Suche
  und führt nie zu einer Herausgabe oder Löschung. Den eigenen Antrag können Sie nicht schließen.

## Dashboards, Anzeige-Apps und Sprache prüfen

| Sie sehen | Worauf Sie achten |
|---|---|
| Einen Baustein „Filter“ | Er schützt nichts: Der Browser hat alle Einträge. Rechte gehören in die Datensicht, die Tabelle oder die Anbindung |
| Summen über große Quellen | Zahlen aus den eigenen Tabellen der App gelten für alle Einträge, die die Person lesen darf. Die Antwort einer Datensicht oder Anbindung kann gekürzt sein; die App sagt das. Ist die Zahl dann noch brauchbar, oder sollte die Datensicht zusammenzählen? |
| Eine Anzeige-App (Abschnitt `display`) | Sie enthält nichts, was schreibt, sendet, exportiert, aufnimmt oder ein Modell fragt. Passt die Datenklasse zu einem Bildschirm, den alle im Vorbeigehen sehen? Eine App über eigene Tabellen nennt weiter die gewöhnliche Tabellenberechtigung; das ist eine Grenze des Manifests |
| Die Berechtigung `media:speech` | Neu oder erweitert: Die App will Sprache aufnehmen und in Text umwandeln lassen. Ist Sprechen nötig? Ist die Klasse hoch genug für das, was gesagt wird (Personen: mindestens `personal`)? |
| Sprachbefehle | Sie können öffnen, filtern, zurücksetzen, aktualisieren, vorlesen und Felder ausfüllen; keiner schreibt. Wird etwas vorgelesen, das andere im Raum nicht hören dürfen? |
| `media:speech` zusammen mit `llm`, E-Mail oder Abläufen | Die App kann den gesprochenen Text weitergeben. Verfolgen Sie, wohin |

Ob am Arbeitsplatz Sprache aufgenommen werden darf, entscheidet die Organisation, nicht diese
Prüfung ([Leitfaden für den Betriebsrat](../../compliance/works-council.md#voice-input), englisch).

## Vier-Augen-Prinzip

Es gibt genau eine Einstellung für alle Module: **Freigaben: Vier-Augen-Prinzip an|aus**
(`approvals.four_eyes` im Plattformkatalog). Der Betrieb schaltet sie im Kern; Studio hat keine
eigene Einstellung, und weder die Vorlage noch das Größenprofil ändert etwas daran. Die Verwaltung
sieht den Wert unter **Verwaltung › Einrichtung › Wer prüft**.

| Zustand | Wirkung in Studio |
|---|---|
| **an** (im Sicherheitsprofil `kritis` immer) | Eine zweite Person gibt frei. Wer die Version beantragt, einen Commit geschrieben oder mitgeschrieben hat, prüft nicht – auch nicht mit einem zweiten Konto oder über eine Rolle, die eine beteiligte Person übertragen hat. Die Meldung lautet: „Sie können Ihre eigene Version nicht prüfen. Es wurde nichts geändert. Bitten Sie eine zweite Person mit der Rolle Studio-Prüfer um die Prüfung.“ (`STUDIO-REVIEW-001`). Auch alle anderen Freigaben gibt eine zweite Person: Verbindungen und andere Konfiguration, Regelwerk, Bestätigen und Aufheben eines Not-Aus, Auskunft und Löschung bei Datenschutzanfragen, das Zurücknehmen von „Jede Änderung prüfen“ |
| **aus** (Vorgabe außerhalb `kritis`) | Wer die nötige Rolle hat, darf auch selbst freigeben, was er oder sie eingereicht hat: die eigene Version (mit der Rolle Studio-Prüfer), eigene Vorschläge für Verbindungen, Konfiguration und Regelwerk, ein selbst ausgelöstes Not-Aus bestätigen und aufheben, eine eigene Datenschutzanfrage freigeben oder ablehnen. Eine Administratorin, die auch Datenverantwortliche ist, gibt beide Freigaben einer Verbindung auf einmal. Das Audit-Log kennzeichnet jede solche Entscheidung mit `selbstfreigabe: true` |

Unabhängig von der Einstellung gilt:

* Die Rollen- und Qualifikationsprüfung bleibt; ohne Prüfrolle gibt niemand frei. Änderungen an
  Betriebsratseinstellungen gibt weiterhin ein Betriebsratsmitglied frei.
* Erneute Anmeldung, Fristen und Begründungen bleiben, und jede Entscheidung steht im Audit-Log.
* Funktionskonten geben nie frei.
* Braucht eine Prüfung mehrere Rollen, geben verschiedene Personen sie.
* Ist der Plattformkatalog nicht eingebunden oder nicht lesbar, gilt das Vier-Augen-Prinzip als an.

## Mitautoren und Vertretung der App

**Mitautoren.** Wer eine App gemeinsam baut, trägt die Mitarbeitenden als Mitautoren ein. In
dieser Version geschieht das über die Schnittstelle `/api/v1/apps/{id}/co-authors` (nur
Eigentümerin und Vertretung der App). Mitautoren erhalten dadurch keine Rechte. Jede danach gespeicherte Änderung
nennt sie als Beitragende; bei eingeschaltetem Vier-Augen-Prinzip prüfen sie diese Version deshalb
nicht. Ist es aus, darf ein Mitautor mit der Rolle Studio-Prüfer freigeben; das Audit-Log
kennzeichnet das mit `selbstfreigabe: true`.

**Vertretung der App.** Apps, die schreiben, senden oder löschen, brauchen vor dem Einreichen eine
Vertretung, die eine andere aktive Person ist. Fehlt sie, lautet die Meldung: „Eine Vertretung
fehlt. Apps und Abläufe, die schreiben, senden oder löschen, brauchen eine Vertretung, die bei Ihrer
Abwesenheit verantwortlich ist; ohne sie kann nicht eingereicht werden. Tragen Sie unter
„Verantwortung“ eine aktive Person ein, die nicht Sie selbst sind.“ (`STUDIO-DEPUTY-001`).

**Bestand.** Jede App steht im Bestandsverzeichnis der Plattform (Eigentümerin, Vertretung, letzte
Freigabe, genutzte Verbindungen mit Wirkung, höchste Datenklasse, letzte Nutzung, Zustand). Studio
liefert diese Angaben ohne Inhalte an die Verwaltung; ist eine Bestätigung älter als 12 Monate,
die App seit 180 Tagen ungenutzt oder fehlt die Vertretung, ist sie dort gekennzeichnet.

## Vertretung eintragen

Wer eine Prüfrolle hat, trägt für Urlaub oder Abwesenheit eine Vertretung ein (*Qualifikation →
Vertretungen*, auch über das Benutzermenü). Zur Auswahl stehen nur Personen, die die gewählten
Rollen selbst haben. Während des Zeitraums gehen Prüfungen auch an die Vertretung; sie entscheidet
nur mit ihren eigenen Rollen, und das Vier-Augen-Prinzip gilt für sie wie für alle.

**Wie lange eine Vertretung dauern darf, legt Ihre Organisation fest** (Vorgabe 90 Tage, bis zu drei
Jahre, etwa für eine Elternzeit). Das Formular nennt die Grenze und lässt kein späteres Enddatum zu.
Für die Verwaltung:

* Die Einstellung heißt `PAPAIA_DEPUTY_MAX_DAYS` (ganze Tage, 1 bis 1095) und gilt für die ganze
  Suite: papaia Flow liest dieselbe Variable, damit beide Module dieselben Zeiträume annehmen. Im
  Helm-Chart heißt sie `global.deputyMaxDays`.
* `PAPAIA_STUDIO_CP_DEPUTY_MAX_DAYS` weicht nur für Studio davon ab. Lassen Sie sie leer, damit
  Studio und Flow nicht auseinanderlaufen.
* Geprüft wird beim Eintragen. Senken Sie die Grenze, bleiben bereits eingetragene Vertretungen bis
  zu ihrem Ende bestehen; sie werden nie nachträglich gekürzt.
* Ein Wert außerhalb von 1 bis 1095 verhindert den Start der Steuerungsebene mit einer Meldung.

## Funktionsänderungen freigeben

Lockert die Verwaltung den Schutz einer Funktion (niedrigere Datenklasse, weniger nötige
Gruppen, mehr Zugriff), gelten die strengeren Werte weiter, bis eine Datenverantwortliche Stelle
zustimmt. Unter **Funktionsänderungen** stehen solche Änderungen mit den bisherigen und den neuen
Werten nebeneinander und dem Namen der Person, die sie vorgeschlagen hat. „Freigeben“ öffnet einen
Dialog mit denselben Werten; erst dort geben Sie frei. Eigene Vorschläge sind als „Ihr Vorschlag“
markiert und können von Ihnen nur freigegeben werden, wenn das Vier-Augen-Prinzip aus ist. Wer den Datenkatalog nur lesen darf, sieht
die Liste ohne Knopf.

## Not-Aus bestätigen

Ein Not-Aus wirkt sofort; eine Person mit der Rolle Not-Aus bestätigt es innerhalb von 48 Stunden,
bei eingeschaltetem Vier-Augen-Prinzip eine andere als die, die es ausgelöst hat. Die Liste nennt die App (und Version) statt einer Kennung. „Bestätigen“
öffnet einen Dialog mit Ebene, Ziel, Grund und Beginn; erst dort bestätigen Sie. Ist die Frist
vorbei, steht bei der Abschaltung **Frist abgelaufen**. Wer die Liste nur lesen darf, sieht keine
Knöpfe.

**Aufheben** geht in zwei Schritten: Jemand beantragt es mit Grund, danach schließt jemand es ab.
Ist das Vier-Augen-Prinzip an, schließt eine andere Person ab als die, die beantragt oder das
Not-Aus ausgelöst hat – auch nicht mit einem zweiten Konto; ein abgelehnter Versuch steht im
Audit-Log („Aufheben verweigert“). Ist es aus, darf dieselbe Person beide Schritte machen.
