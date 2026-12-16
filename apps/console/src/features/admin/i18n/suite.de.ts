/** Deutsche Texte der Suite-Anbindung (Herkunft und Datenverantwortung von Quellen). */
export const suiteAdminDe = {
  admin: {
    connectors: {
      origin: "Herkunft",
      originManual: "Von Hand eingetragen",
      originPlatform: "Plattform: {addon} / {id}",
      originPlatformVersion: "Plattform: {addon} / {id} (Version {version})",
      dataOwner: "Datenverantwortung",
      dataOwnerMissing: "Nicht festgelegt",
      dataOwnerGroup: "Gruppe {name}",
      dataOwnerPerson: "Person {name}",
    },
  },
  kill: {
    levels: { source: "Plattformquelle" },
  },
  adminArea: {
    sources: {
      title: "Anbindungen",
      intro: "Alles, was die papaia-Plattform anbietet, erscheint hier ohne Handarbeit, sobald ein Add-on installiert ist. Ein Angebot erlaubt noch nichts: „Verbinden“ legt einen Vorschlag an. Nutzbar wird die Anbindung erst, wenn eine zweite Person aus der Verwaltung und die Datenverantwortung zugestimmt haben. Danach werden die Funktionen wie bei jeder Anbindung festgeschrieben.",
      caption: "Anbindungen aus dem Plattformkatalog",
      connection: "Anbindung",
      provider: "Anbieter",
      kind: "Art",
      kinds: { mcp: "Anbindung über MCP", rest: "REST-Schnittstelle", ui: "Oberfläche", me: "Persönlicher Bereich" },
      functions: "Funktionen",
      functionsHint: "Wie im Plattformkatalog deklariert. Funktionen und Datenklassen legen Sie nach der Zustimmung fest.",
      noFunctions: "Keine Funktionen deklariert",
      effects: { read: "liest", write: "schreibt", delete: "löscht", send: "sendet", check: "prüft" },
      maxClass: "Höchste Datenklasse",
      state: "Stand",
      offered: "Angeboten",
      missing: "Nicht mehr vorhanden",
      notConnectable: "Nicht verbindbar",
      connectedAs: "Verbunden als {names}",
      connect: "Verbinden",
      connectLabel: "{title} verbinden",
      connectTitle: "{title} verbinden",
      connectIntro: "Legt einen Vorschlag an. Jemand aus der Verwaltung und die Datenverantwortung müssen zustimmen; ist das Vier-Augen-Prinzip an, nicht Sie selbst.",
      name: "Name der Verbindung",
      nameHint: "Buchstaben, Ziffern, Punkt, Binde- und Unterstrich; höchstens 64 Zeichen.",
      owner: "Datenverantwortung",
      ownerHint: "„group:“ mit dem Namen der Gruppe oder „person:“ mit der Kennung der Person. Diese Stelle muss zustimmen und entscheidet später über Lockerungen.",
      propose: "Vorschlag anlegen",
      proposed: "Vorschlag angelegt. Er wartet auf die Verwaltung und die Datenverantwortung.",
      errors: {
        name: "Bitte einen gültigen Namen eingeben.",
        owner: "Bitte „group:“ mit dem Namen der Gruppe oder „person:“ mit der Kennung der Person eingeben.",
      },
    },
    kill: {
      levelHint: { source: "Alle Verbindungen aus einer Plattformquelle, z. B. alle Verbindungen zu Paperless" },
      targetHint: { source: "„platform:“ mit dem Namen des Add-ons, für eine einzelne Anbindung danach ein Schrägstrich und ihr Name, z. B. platform:paperless" },
    },
  },
  audit: {
    events: {
      config: { approval_recorded: "Erste von zwei Zustimmungen erteilt" },
      platform: { sources_changed: "Angebotene Plattformquellen geändert" },
    },
  },
};
