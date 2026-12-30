/**
 * German texts of release 0.2, merged into the shared catalog by `extend`
 * (keys never overwrite existing ones). Feature areas keep their own catalog
 * files (contract §0.3); this module only assembles them and holds the few
 * cross-cutting additions to existing namespaces (status labels, error codes,
 * data sheet, runner).
 */
import { adminArea02De } from "../features/admin/i18n/release02.de";
import { manifestFormDe } from "../features/builder/manifest/i18n/de";
import { handoverDe } from "../features/handover/i18n/de";
import { deputiesDe } from "../features/deputies/i18n/de";
import { processesDe } from "../features/processes/i18n/de";
import { sharingDe } from "../features/myapps/i18n/de";
import { securitySheetDe } from "../features/security/i18n/de";
import { inboxDe } from "../features/inbox/i18n/de";
import { kioskDe } from "../features/kiosk/i18n/de";
import { deviceDe } from "../features/runner/i18n/de";
import { myDataDe } from "../features/mydata/i18n/de";
import { uploadDe } from "../features/upload/i18n/de";
import { worksCouncil02De } from "../features/workscouncil/i18n/de";

export const release02De = {
  upload: uploadDe,
  manifestForm: manifestFormDe,
  deputies: deputiesDe,
  processes: processesDe,
  handover: handoverDe,
  sharing: sharingDe,
  securitySheet: securitySheetDe,
  inbox: inboxDe,
  kiosk: kioskDe,
  device: deviceDe,
  myData: myDataDe,
  worksCouncil: worksCouncil02De.worksCouncil,
  adminArea: adminArea02De,
  status: {
    private: "Privat",
    testgroup: "Testgruppe",
    post_review_pending: "Prüfung ausstehend",
    self_approved: "Selbst freigegeben",
    no_approval_needed: "Keine Freigabe nötig",
    rejected: "Nicht freigegeben",
    preview: "Vorschau",
  },
  runner: {
    status: {
      private: "Privat",
      testgroup: "Testgruppe",
      post_review_pending: "Prüfung ausstehend",
      reviewed: "Geprüft",
      self_approved: "Selbst freigegeben",
      no_approval_needed: "Keine Freigabe nötig",
      rejected: "Nicht freigegeben",
      preview: "Vorschau",
      withVersion: "{status} · Version {version}",
    },
    access: {
      media: "Bittet Sie um Fotos (aufgenommen in einem Dialog der Plattform, ohne Standortdaten)",
      speech: "Darf Gesprochenes aufnehmen und in Text umwandeln lassen (Mikrofon, erst nach einem Druck auf „Sprechen“)",
      offline: "Kann neue Einträge ohne Verbindung auf diesem Gerät zwischenspeichern",
    },
    dataAccess: {
      platformIdentity: "Ein Teil der Daten wird mit den Rechten der Plattform gelesen, nicht mit Ihren eigenen. Sie sehen nur, was die Sicht für Ihre Gruppen freigibt.",
    },
  },
  browse: {
    statusMeaning: {
      private: "Privat: Die App läuft, aber nur für die Person, die sie gebaut hat. Freigegeben, ohne dass jemand anderes sie geprüft hat.",
      testgroup: "Testgruppe: Die App läuft für eine kleine, benannte Testgruppe. Eine fachliche Prüfung steht noch aus.",
      post_review_pending: "Prüfung ausstehend: Die App ist schon nutzbar und wird innerhalb der vereinbarten Frist nachträglich geprüft.",
      self_approved: "Selbst freigegeben: Die Person, die diese Version gebaut hat, hat sie auch freigegeben.",
      no_approval_needed: "Keine Freigabe nötig: Diese Version musste niemand freigeben, und niemand hat sie geprüft.",
      rejected: "Nicht freigegeben: Eine Prüfung hat diese Version abgelehnt. Die App ist eingefroren.",
      preview: "Vorschau: ein Entwurf mit Beispieldaten, keine freigegebene Version.",
    },
  },
  catalog: {
    platformIdentity: "Läuft mit Plattformrechten",
  },
  dataSheet: {
    identity: {
      title: "Wessen Rechte gelten",
      person: "Die Rechte der angemeldeten Person, bis zum Quellsystem.",
      platform: "Mit Plattformrechten gelesen: {sources}. Dort begrenzen nur Gruppen, Parameter und die Mindestgruppengröße, was eine Person sieht.",
    },
  },
  myApps: {
    ...worksCouncil02De.myApps,
    auditRelevant: {
      title: "Jede Änderung begutachten lassen",
      intro: "Für Audits (zum Beispiel IFS, ISO 9001) muss jede Änderung dieser App geprüft werden, auch reine Textänderungen.",
      on: "Audit-relevant",
      off: "Nicht audit-relevant",
      short: "Audit-relevant",
      forcedBadge: "Von der Verwaltung gesetzt",
      manifestHint: "Verantwortliche setzen das im Editor im Manifest der App. So wird die Einstellung mit der App versioniert.",
      edit: "Im Editor ändern",
      force: "Von der Verwaltung erzwingen",
      forceHint: "Erzwungen gilt die Prüfpflicht unabhängig von der App. Ist das Vier-Augen-Prinzip an, muss sie eine andere Person aufheben als die, die sie gesetzt hat.",
      forceTitle: "Prüfpflicht erzwingen",
      forceIntro: "Ab sofort braucht jede neue Version dieser App eine Prüfung.",
      liftTitle: "Erzwungene Prüfpflicht aufheben",
      liftIntro: "Ist das Vier-Augen-Prinzip an, muss das eine andere Person bestätigen als die, die die Prüfpflicht gesetzt hat. Die Einstellung der App selbst bleibt bestehen.",
      confirm: "Bestätigen",
      saved: "Gespeichert.",
      line: "Audit-relevant: Jede Änderung dieser App wird geprüft.",
      forcedLine: "Audit-relevant (von der Verwaltung gesetzt): Jede Änderung dieser App wird geprüft.",
    },
  },
  audit: {
    eventGroups: { worksCouncil: "Betriebsrat", kiosk: "Kiosk-Geräte" },
    events: {
      app: { audit_relevant_changed: "Prüfpflicht für jede Änderung geändert" },
      draft: { imported: "Dateien importiert" },
      release: { post_review_reverted: "Nach Prüfung zurückgenommen" },
      review: { escalated: "Prüfung eskaliert" },
      deputy: { added: "Vertretung eingetragen", removed: "Vertretung entfernt" },
      profile: { proposed: "Größenprofil vorgeschlagen", bootstrap_activated: "Größenprofil von der einzigen Person in der Plattformverwaltung aktiviert" },
      catalog: {
        creation_proposed: "Neue Anbindung vorgeschlagen",
        creation_approved: "Neue Anbindung bestätigt",
        creation_rejected: "Neue Anbindung abgelehnt",
        seed_applied: "Startkatalog übernommen",
      },
      principal: { access_revoked: "Alle Sitzungen beendet" },
      me: { settings_changed: "Einstellung in „Mein Bereich“ geändert", data_erased: "Daten in „Mein Bereich“ gelöscht" },
      subject: { self_requested: "Antrag über „Meine Daten“", rectified: "Berichtigung erledigt" },
      wc: {
        item_published: "Dem Betriebsrat vorgelegt",
        objection_raised: "Einspruch erhoben",
        objection_withdrawn: "Einspruch zurückgenommen",
        agreement_recorded: "Vereinbarung festgehalten",
        deemed_consent: "Zustimmung durch Fristablauf",
        digest_settings_changed: "Einstellungen der Mail-Erinnerung geändert",
        digest_sent: "Mail-Erinnerung verschickt",
      },
      branding: { changed: "Erscheinungsbild geändert" },
      build_request: {
        created: "Baurecht angefragt",
        closed: "Baurecht-Anfrage erledigt",
      },
      integration_request: {
        created: "Freischaltung einer Anbindung für Apps angefragt",
      },
      flow_enable_request: {
        created: "Freischaltung eines Ablaufs angefragt",
        declined: "Anfrage zur Freischaltung abgelehnt",
        fulfilled: "Ablauf für Apps freigeschaltet",
      },
      data_handover: {
        received: "Übergabe aus Data erhalten",
        checked: "Übergabe aus Data von Data bestätigt",
        refused: "Übergabe aus Data von Data abgelehnt",
        drafted: "Entwurf aus Data-Übergabe angelegt",
      },
      kiosk: {
        device_created: "Kiosk-Gerät angelegt",
        device_changed: "Kiosk-Gerät geändert",
        enrolment_code_issued: "Einrichtungscode erzeugt",
        device_enrolled: "Kiosk-Gerät eingerichtet",
        device_revoked: "Kiosk-Gerät gesperrt",
      },
    },
  },
  newApp: {
    knowledge: {
      title: "Wo Daten für diesen Zweck liegen",
      intro: "Hinweise aus der KI-Landkarte Ihrer Organisation, gefiltert nach Ihren Rollen.",
      connected: "Verbunden",
      connectorText: "Über die Anbindung {integration} nutzbar. Beantragen Sie in der App diese Berechtigungen:",
      scopes: "Vorgeschlagene Berechtigungen",
      notConnected: "Nicht verbunden",
      notConnectedText: "Dieses System ist für Sie nicht verbunden. Fragen Sie die Plattformverwaltung.",
      reference: "Nachschlagewerk",
      referenceText: "Eine Dokumentensammlung zum Nachlesen, keine Datenquelle für Apps.",
    },
    sameName: "Sie haben schon eine App mit dem Namen „{name}“. Öffnen Sie diese und laden Sie dort in den Entwurf hoch, statt eine zweite App anzulegen.",
    openExisting: "„{name}“ öffnen",
  },
  builder: {
    rules: {
      title: "Bauregeln",
      intro: "Die Regeln der Plattform zum Einfügen in einen KI-Chat: Daten nur über das SDK, keine Netzwerkaufrufe, nur geprüfte Bibliotheken.",
      copy: "Für einen KI-Chat kopieren",
      copied: "Kopiert.",
      pack: "Regeln",
      libraries: "Geprüfte Bibliotheken",
      library: "Bibliothek",
      version: "Version",
      license: "Lizenz",
      purpose: "Wofür",
    },
  },
  inventory: {
    auditRelevant: "Audit-relevant",
  },
  errors: {
    codes: {
      "STUDIO-HANDOVER-001": "Die Übergabe aus Data konnte nicht gelesen werden. Es wurde nichts gespeichert.",
      "STUDIO-DATA-001": "Data ist gerade nicht erreichbar. Es werden keine Werte angezeigt.",
      "STUDIO-DATA-003": "Für diese Kennzahl liefert Data keine Werte, die Sie sehen dürfen.",
      "STUDIO-BUILD-001": "Sie dürfen in Studio noch keine Apps bauen. Es wurde nichts gespeichert.",
      corrections_open_limit: "Bitte warten Sie auf die Antwort zu Ihren offenen Berichtigungen. Mehr als zehn gleichzeitig sind nicht möglich.",
      handover_not_checked: "Data hat diese Auswertung für Sie noch nicht bestätigt.",
      handover_bindings_changed: "Der Entwurf muss genau die Kennzahlen der Übergabe binden. Es wurde nichts gespeichert.",
      pending_creation: "Dieser Eintrag wartet noch auf die Freigabe und kann so lange nicht verwendet werden.",
      secret_ref_forbidden: "Dieses Geheimnis darf der Eintrag nicht verwenden. Erlaubt sind nur die Verweise auf Geheimnisse, die der Betrieb für Studio eingerichtet hat.",
      token_endpoint_not_allowed: "Diese Anmeldeadresse steht nicht auf der Liste, die der Betrieb freigegeben hat.",
      import_too_large: "Das Archiv ist zu groß (höchstens 10 MiB gepackt und 25 MiB entpackt).",
      import_too_many_files: "Das Archiv enthält mehr Dateien, als erlaubt sind.",
      import_compression_ratio: "Eine Datei im Archiv ist ungewöhnlich stark gepackt und wurde deshalb abgelehnt.",
      import_path_invalid: "Das Archiv enthält einen unzulässigen Pfad (absoluter Pfad, „..“, Verknüpfung oder verschlüsselter Eintrag).",
      import_duplicate_path: "Zwei Dateien haben denselben Namen, wenn man Groß- und Kleinschreibung nicht unterscheidet.",
      works_council_pending: "Die Frist des Betriebsrats läuft noch. Die Version geht danach automatisch live.",
      works_council_objection: "Der Betriebsrat hat Einspruch erhoben. Die Version bleibt angehalten, bis er den Einspruch zurücknimmt oder eine Vereinbarung festhält.",
      objection_period_over: "Die Einspruchsfrist ist abgelaufen.",
      deputy_period_invalid: "Die Vertretung dauert länger, als Ihre Organisation erlaubt.",
      deputy_unknown: "Diese Person wurde nicht gefunden. Wählen Sie jemanden aus der Liste.",
      deputy_not_qualified: "Diese Person hat nicht jede der gewählten Rollen und kann Sie dafür nicht vertreten.",
      data_source_dsn_invalid: "Die Verbindungsangaben sind nicht gültig.",
      view_sql_forbidden_construct: "Die Abfrage enthält einen nicht erlaubten Befehl. Erlaubt ist genau eine lesende Abfrage (SELECT oder WITH).",
      view_class_exceeds_service_max: "Eine Sicht mit Plattformrechten darf höchstens die Datenklasse haben, die Ihr Regelwerk dafür erlaubt.",
      branding_text_too_long: "Der Text ist zu lang. Der Name darf höchstens 40, die Zusatzzeile höchstens 60 Zeichen haben.",
      branding_accent_invalid: "Die Akzentfarbe muss ein Hex-Wert mit sechs Stellen sein, zum Beispiel #1b5e8c.",
      branding_accent_contrast: "Auf dieser Farbe erreicht weder weiße noch schwarze Schrift einen Kontrast von 4,5 : 1. Wählen Sie einen helleren oder dunkleren Ton.",
      branding_logo_empty: "Die Datei ist leer.",
      branding_logo_too_large: "Das Logo ist größer als erlaubt (höchstens ein halbes Megabyte).",
      branding_logo_type: "Als Logo eignen sich nur PNG-, JPEG-, WebP- und SVG-Bilder.",
      branding_logo_unsafe: "Die SVG-Datei enthält Skripte, eingebettete Inhalte oder Ereignis-Attribute und kann nicht verwendet werden.",
      branding_version_conflict: "Jemand anderes hat das Erscheinungsbild inzwischen geändert. Laden Sie die Seite neu und versuchen Sie es noch einmal.",
    },
  },
};
