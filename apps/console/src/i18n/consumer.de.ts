/**
 * German strings for the app users' side of the console (ADR-0063): catalog
 * search, favourites, the phone frame bar, offline hints and the reporter's
 * own problem reports. Merged into the shared catalog with `extend`, so a key
 * defined here must not exist in `de.ts`, `user.de.ts` or `release02.de.ts`.
 */
export const consumerDe = {
  assistantDraft: {
    opening: "Der Entwurf aus dem Chat wird geöffnet …",
    title: "Assistant hat „{name}“ für Sie vorbereitet",
    sharing: "Zum Teilen später nötig: {text}",
    private: "Die App wird als privater Entwurf angelegt. Nur Sie sehen sie, bis Sie sie teilen und die Prüfung durchläuft.",
    create: "Entwurf anlegen",
  },
  browse: {
    sortRelevance: "Beste Treffer",
    didYouMean: "Meinten Sie",
    searchTipsTitle: "So finden Sie eher etwas",
    searchTips: {
      spelling: "Prüfen Sie die Schreibweise oder verwenden Sie ein kürzeres Wort, zum Beispiel „Urlaub“ statt „Urlaubsanträge“.",
      fewer: "Alle Suchwörter müssen vorkommen. Lassen Sie ein Wort weg, wenn Sie nichts finden.",
    },
  },
  frameUi: {
    automatedShort: "KI-Modell",
  },
  favourites: {
    title: "Favoriten",
    recentTitle: "Zuletzt genutzt",
    clearRecent: "Liste leeren",
    label: "Favorit",
    toggle: "Favorit: {app}",
    myDataTitle: "Favoriten und zuletzt genutzte Apps",
    myDataIntro: "Nur Sie sehen diese Listen. Gespeichert wird, welche Apps Sie markiert oder zuletzt geöffnet haben, nicht wann und nicht wie oft. Die Verantwortlichen einer App erfahren davon nichts.",
    myDataFavourites: "Favoriten: {count}",
    myDataRecent: "Zuletzt genutzt: {count} (höchstens 8)",
  },
  device: {
    offline: {
      needsConnection: "Braucht Verbindung",
      whatWorksTitle: "Ohne Netzverbindung",
      appsNeedConnection: "Apps lassen sich ohne Verbindung nicht öffnen oder neu laden. Eine bereits geöffnete App, die das erlaubt, speichert neue Einträge auf diesem Gerät.",
    },
  },
  reportNext: {
    title: "Was passiert jetzt?",
    owners: "Die Verantwortlichen der App erhalten Ihre Meldung. Sie sehen, dass jemand gemeldet hat, aber nicht, wer.",
    security: "Weil die App verdächtig wirkt, wurde zusätzlich das Sicherheitsteam informiert.",
    access: "Die Verantwortlichen prüfen, ob Sie den fehlenden Zugriff erhalten können.",
    status: "Sobald die Meldung bearbeitet ist, steht sie unter „Meine Meldungen“ als erledigt.",
    urgent: "Ist es dringend, rufen Sie den Helpdesk an und nennen Sie den Support-Code.",
    myReports: "Meine Meldungen ansehen",
  },
  myReports: {
    title: "Meine Meldungen",
    intro: "Probleme, die Sie über „Problem melden“ geschickt haben, und ihr Stand. Nur Sie sehen diese Liste; Ihr Text wird hier nicht angezeigt.",
    app: "App",
    category: "Worum ging es",
    sent: "Gesendet",
    status: "Stand",
    supportCode: "Support-Code",
    open: "In Bearbeitung",
    resolved: "Erledigt",
    appUnavailable: "App nicht mehr verfügbar",
    emptyTitle: "Keine Meldungen",
    empty: "Sie haben noch kein Problem gemeldet. Das geht in jeder App über „Problem melden“ in der Leiste oben.",
    toMyData: "Zu „Meine Daten“",
  },
};
