# Mail, Webhooks und Abläufe aus Apps

*English version: [Outbound mail and more](../outbound-mail-and-workflows.md).*

Ein Antrag, eine Erinnerung oder eine Meldung muss manchmal eine App verlassen: als Mail an ein festes
Postfach, als Aufruf eines anderen Systems (Webhook) oder als Ablauf in papaia Flow. Soll jemand
über einen Antrag entscheiden, nehmen Sie papaia Flow: Die App zeigt dann auch, was daraus wurde.

## Was immer gilt

- **Apps wählen nie eine Adresse.** Die Verwaltung legt Ziele an; eine App nennt nur den Namen.
- Vor jedem Senden vergleicht die Plattform, was die App in dieser Sitzung gelesen hat, mit dem, was
  das Ziel bekommen darf. Liegt die Datenklasse darüber oder dürfen die Lesenden dort nicht alles sehen,
  wird nichts gesendet (`ifc_egress_label`).
- Besondere Kategorien und Berufsgeheimnisse gehen nie per Mail hinaus. Empfänger außerhalb der eigenen
  Mail-Domains bekommen höchstens, was das Regelwerk erlaubt (`mail_external_max_class`).
- Mails sind reiner Text, und jedes Ziel hat eine Obergrenze pro Stunde.

## Einen Ablauf für Apps freischalten

1. Jemand baut eine App, wählt im Baukasten einen Ablauf und klickt auf **Freischaltung anfragen**. Die
   Plattformverwaltung bekommt dazu eine Aufgabe.
2. Die Aufgabe öffnet **Datenkatalog › Ausgehende Ziele** mit einem ausgefüllten Formular. Prüfen Sie
   Name, höchste Datenklasse und die Gruppen, die Anträge in papaia Flow lesen. Behalten Sie den
   vorgeschlagenen Namen: Die App, die gerade gebaut wird, benutzt ihn schon.
3. Jemand aus der Verwaltung gibt den Vorschlag unter **Richtlinien und Regelwerke › Offene
   Änderungen** frei, bei eingeschaltetem Vier-Augen-Prinzip eine zweite Person. Damit ist die Anfrage erledigt, und der Ablauf lässt sich starten.

**Ablehnen** schließt eine Anfrage, ohne etwas freizuschalten. Nennen Sie einen Grund; die Person, die
angefragt hat, liest ihn im Baukasten. Die Anbindungsverwaltung sieht offene Anfragen, entscheidet aber
nicht darüber. Eine Anfrage ohne Antwort endet nach 90 Tagen. Der Vorschlag nennt weder Adresse noch
Anbindung: Genutzt wird papaia Flow dieser Plattform, im Namen der Person, die den Antrag sendet. Signale
und ein Flow außerhalb des Plattformkatalogs werden als Konfiguration eingerichtet
([Vertrag, englisch](../../contracts/studio-flow.md)).

## Mail- und Webhook-Ziele

Diese Ziele sind Konfigurationsdokumente. Sie werden mit `papaia-studio config apply` eingespielt und
ebenso freigegeben. Unter **Ausgehende Ziele** stehen sie nur zur Ansicht.
Beispiele, die Einstellungen für den Mailversand und die Prüfung der Signatur im empfangenden System stehen
in der [englischen Fassung](../outbound-mail-and-workflows.md#targets-administrator).

## Was Nutzende sehen, wenn etwas nicht geht

| Grund | Anzeige im Baustein „Ablauf starten“ |
|---|---|
| Flow darf noch nicht im Namen der Person handeln | Über der App steht **Vollmacht erteilen**; die Seite von papaia Flow öffnet sich in einem neuen Tab, die Eingaben bleiben |
| Eine Eingabe passt nicht zum Ablauf | Das Feld ist markiert, mit dem Grund |
| Flow nimmt gerade keine weiteren Anträge an | Hinweis, es später zu versuchen; die Eingaben bleiben |
| Der Ablauf lässt sich nicht starten | Hinweis, die verantwortliche Person der App zu informieren |
| Flow antwortet nicht | „Stand gerade nicht verfügbar“ |
