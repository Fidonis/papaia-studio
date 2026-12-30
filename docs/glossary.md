# Glossary / Glossar

Terms of the papaia Studio interface in German and English, aligned with the
glossary of papaia Flow so that one word means one thing across the suite. The
German interface texts are checked against the list of words not used
(`apps/console/test/i18n.test.ts`, "German terminology").

Die Begriffe der Oberfläche von papaia Studio auf Deutsch und Englisch,
abgestimmt mit dem Glossar von papaia Flow: ein Wort bedeutet in der ganzen
Suite eine Sache.

## Terms / Begriffe

| Deutsch | English | Identifier | Bedeutung / Meaning |
|---|---|---|---|
| App | app | `app` | Eine Anwendung, die im Katalog erscheint und im Browser läuft. / An application listed in the catalog that runs in the browser. |
| Baukasten | builder | `builder` | Der Editor, in dem Apps aus Bausteinen entstehen. / The editor in which apps are made from blocks. |
| Baustein | block | `block` | Nur im Editor: ein Eintrag der Palette. In Studio legt er ein Element auf eine Seite (Formular, Tabelle, Kennzahl); in Flow wird er zu einem Schritt. / Editor only: a palette entry. In Studio it places an element on a page; in Flow it becomes a step. |
| Seite | page | `screen` | Eine Seite einer Baustein-App. / One page of a block app. |
| Vorlage | template | `template` | Eine fertige Beispiel-App mit Beispielinhalten zum Kopieren. Startpunkte des Baukastens sind neutral. / A ready-made example app with sample content; builder starting points are neutral. |
| Verbindung | connection | `connector` | Freigegebene Einrichtung, um ein Zielsystem zu erreichen (dasselbe Wort wie in Flow). / Approved configuration to reach a target system (same word as in Flow). |
| Funktion | tool | `tool` | Eine festgeschriebene Aktion einer Verbindung (lesen, ändern, löschen). / A pinned action of a connection. |
| Datensicht | data view | `view` | Eine von der Verwaltung freigegebene Abfrage mit klassifizierten Spalten. / An approved query with classified columns. |
| Datenquelle | data source | `source` | Woher ein Baustein seine Daten liest (Tabelle der App, Datensicht, Funktion). / Where a block reads its data. |
| Datenklasse | data class | `data_class` | Schutzbedarf von Daten (öffentlich bis besondere Kategorien). / Protection level of data. |
| Datenweg | data path | `flow` (admin) | Welche Daten eine App von wo nach wo bewegt (Verwaltung, Datenschutz). Nicht „Datenfluss“: ein Ablauf ist ein Begriff von Flow. / Which data an app moves from where to where; not "flow", which is a Flow term. |
| Freigabe | approval | `approval` | Nur die Entscheidung einer angemeldeten Person über eine Version oder einen Vorschlag. / Only a decision by an authenticated person. |
| Zur Freigabe einreichen | submit for approval | `publish request` | Die eine Aktion, mit der eine Version zur Prüfung geht, im Baukasten wie in der Code-Ansicht. / The one action that sends a version for review, in both builder modes. |
| Veröffentlicht | published | `released` | Eine Version ist für ihr Publikum sichtbar. Nicht „freigegeben“. / A version is visible to its audience. |
| Für Sie sichtbar | visible to you | `visible` | Eine App, die die Person öffnen darf. Nicht „freigegeben“. / An app the person may open. |
| Datenberechtigung | data permission | `permission` | Was eine App lesen oder ändern darf. Nicht „Freigabe“. / What an app may read or change. |
| Prüfung | review | `review` | Die Prüfung vor oder nach dem Veröffentlichen. Im Katalog steht, ob geprüft wurde („Geprüft“, „Keine Freigabe nötig“), und das Risiko in Worten. / The check before or after publishing; the catalog says whether a review took place, and the risk in words. |
| Stufe (G, T, H, K) | tier | `tier` | Wie streng eine Version geprüft wird. Nur in Verwaltung, Prüfung und Code-Ansicht. / How strictly a version is reviewed; admin, review and code view only. |
| Qualifikation | qualification | `qualification` | Die Stufe (Q1–Q4), die eine Person für bestimmte Apps braucht. / The level a person needs for certain apps. |
| Schulung | training | `training` | Die Tätigkeit, mit der man eine Qualifikation erwirbt. / The activity that earns a qualification. |
| Regelwerk | policy preset | `preset` | Die Einstellungen der Organisation für Prüfung, Datenklassen und Mitbestimmung. / The organisation's settings for review, data classes and co-determination. |
| Ansprechperson des Teams | team contact | `champion` | Wer im Team neben der Führungskraft Stufe-T-Prüfungen übernimmt. / Who reviews tier T besides the manager. |
| Anbindung | connection | `platform-sources` | Ein über den Plattformkatalog angebundenes System, wie es alle papaia-Module sehen (Seite „Verwaltung › Anbindungen“). Eine Verbindung entsteht daraus erst nach Zustimmung. / A system connected through the platform catalog, as every papaia module sees it. |
| Plattformverwaltung | platform administration | `platform_admin` | Wer die Plattform betreibt und Verbindungen einrichtet. / Who runs the platform. |
| Assistent | assistant | `assistant` | Erstellt aus einer Beschreibung einen Entwurf; die Person entscheidet. / Builds a draft from a description. |

## Words not used / Nicht verwendet

| Nicht | Stattdessen |
|---|---|
| Connector | Verbindung |
| Verfügbare Quellen (als Seiten- oder Listentitel) | Anbindungen |
| Datenansicht | Datensicht |
| Qualifizierung | Qualifikation (Stufe) oder Schulung (Tätigkeit) |
| Champion | Ansprechperson des Teams |
| Preset | Regelwerk |
| Datenfluss, Datenflüsse | Datenweg, Datenwege |
| Freigabe für Sichtbarkeit, Berechtigung oder Zustand | für Sie sichtbar, Datenberechtigung, veröffentlicht |

Shared with papaia Flow: Baustein (editor palette entry), Verbindung
(connection), Freigabe (decision only). Flow's own terms (Ablauf, Schritt,
Auslöser, Lauf, Pfad, Anbieter, Positionsmarke, Lauf-Identität) do not appear in
Studio's interface.
