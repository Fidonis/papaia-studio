"""Plain-language messages for reason codes and check findings (de, en).

Rules for every text in this catalog:

* plain language, addressed to the person who sees it, with a next step;
* **no placeholders**: messages never interpolate resource names (connector,
  tool, view, table, app owner), because the viewer may not be allowed to
  know that a resource exists. Author-facing details such as file and line
  are shown next to the message by the caller, never inside it;
* every key exists in every supported language (enforced by tests).

Key families: ``policy.<reason>``, ``check.<check code>``, ``fix.<check
code>.title`` / ``fix.<check code>.explain`` (guided fixes, M5),
``preset.invalid``, ``preset.floor.<field>`` and ``preset.help.<field>``
(policy editor, C6), ``connector.<problem>`` (configuration documents) and
``review.<case>`` (review answers).
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Final

from papaia_studio_core.checks.findings import CheckCode
from papaia_studio_core.decision import ReasonCode

__all__ = [
    "CONFIG_MESSAGE_KEYS",
    "DEFAULT_LOCALE",
    "FIX_CODES",
    "MESSAGES",
    "PRESET_FLOOR_FIELDS",
    "PRESET_HELP_FIELDS",
    "REVIEW_MESSAGE_KEYS",
    "SUPPORTED_LOCALES",
    "message",
    "message_keys",
]

SUPPORTED_LOCALES: Final = ("en", "de")
DEFAULT_LOCALE: Final = "en"

_POLICY: dict[ReasonCode, tuple[str, str]] = {
    ReasonCode.OK: ("Allowed.", "Erlaubt."),
    ReasonCode.TENANT_MISMATCH: (
        "This app is not available in your organisation.",
        "Diese App ist in Ihrer Organisation nicht verfügbar.",
    ),
    ReasonCode.KILLED: (
        "This function has been switched off by the administrators for now. Please try again "
        "later or report the problem.",
        "Diese Funktion wurde von der Verwaltung vorübergehend abgeschaltet. Bitte versuchen "
        "Sie es später erneut oder melden Sie das Problem.",
    ),
    ReasonCode.UNDECLARED: (
        "This app tried to do something it has not declared. The request was blocked.",
        "Diese App wollte etwas tun, das sie nicht angemeldet hat. Die Anfrage wurde blockiert.",
    ),
    ReasonCode.UNAPPROVED: (
        "This function of the app has not been approved yet.",
        "Diese Funktion der App ist noch nicht freigegeben.",
    ),
    ReasonCode.USER_FORBIDDEN: (
        "You do not have access to this data. If you need it, ask your supervisor or the data "
        "owner.",
        "Sie haben keinen Zugriff auf diese Daten. Wenn Sie ihn benötigen, wenden Sie sich an "
        "Ihre Führungskraft oder die verantwortliche Stelle.",
    ),
    ReasonCode.AUTHOR_CEILING: (
        "This app has not been reviewed yet and may only use data its author may use. Ask the "
        "author to request a review.",
        "Diese App ist noch nicht geprüft und darf nur Daten nutzen, die auch ihre Autorin oder "
        "ihr Autor nutzen darf. Bitten Sie um eine Prüfung.",
    ),
    ReasonCode.CLASS_POLICY: (
        "Your organisation's data protection rules do not allow this for this kind of data.",
        "Die Datenschutzregeln Ihrer Organisation erlauben das für diese Art von Daten nicht.",
    ),
    ReasonCode.LLM_ROUTE_UNAVAILABLE: (
        "No model is enabled for this kind of data.",
        "Für diese Art von Daten ist kein Modell freigeschaltet.",
    ),
    ReasonCode.CONSTRAINT: (
        "This request goes beyond what the app is allowed to ask for.",
        "Diese Anfrage geht über das hinaus, was die App abfragen darf.",
    ),
    ReasonCode.RATE_LIMITED: (
        "Too many requests in a short time. Please wait a moment and try again.",
        "Zu viele Anfragen in kurzer Zeit. Bitte warten Sie einen Moment und versuchen Sie es "
        "erneut.",
    ),
    ReasonCode.SCHEMA_DRIFT: (
        "A connected system has changed. The app is paused until the change has been checked.",
        "Ein verbundenes System hat sich geändert. Die App ist pausiert, bis die Änderung "
        "geprüft ist.",
    ),
    ReasonCode.SOURCE_MISSING: (
        "A connected system is no longer offered by the platform. The app cannot use it until it "
        "is back.",
        "Ein verbundenes System wird von der Plattform nicht mehr angeboten. Die App kann es "
        "erst wieder nutzen, wenn es zurück ist.",
    ),
    ReasonCode.QUALIFICATION_REQUIRED: (
        "This step needs a higher builder qualification. The training catalog shows which module "
        "unlocks it.",
        "Für diesen Schritt ist eine höhere Builder-Qualifikation nötig. Im Schulungskatalog "
        "sehen Sie, welches Modul ihn freischaltet.",
    ),
    ReasonCode.QUALIFICATION_EXPIRED: (
        "Your qualification has expired. You can still maintain your drafts; renew it to share or "
        "activate again.",
        "Ihre Qualifikation ist abgelaufen. Entwürfe können Sie weiter pflegen; zum Teilen oder "
        "Aktivieren erneuern Sie sie bitte.",
    ),
    ReasonCode.ATTRIBUTE_REQUIRED: (
        "This kind of data needs an additional authorisation that you do not have.",
        "Für diese Art von Daten ist eine zusätzliche Berechtigung nötig, die Sie nicht haben.",
    ),
    ReasonCode.ACCOUNT_NOT_PERSONAL: (
        "Shared or technical accounts cannot build, activate or approve apps. Please use your "
        "personal account.",
        "Gemeinsame oder technische Konten können keine Apps bauen, aktivieren oder "
        "freigeben. Bitte nutzen Sie Ihr persönliches Konto.",
    ),
    ReasonCode.SEPARATION_OF_DUTIES: (
        "You cannot approve this version because you were involved in it. Another reviewer has to "
        "approve it.",
        "Sie können diese Version nicht freigeben, weil Sie daran beteiligt waren. Eine andere "
        "Person muss sie prüfen.",
    ),
    ReasonCode.SERVICE_VIEW_CLASS: (
        "This data would be read with the platform's rights instead of your own, which is not "
        "allowed for data this sensitive. The administrators have to connect it differently.",
        "Diese Daten würden mit den Rechten der Plattform statt mit Ihren eigenen gelesen. Für so "
        "sensible Daten ist das nicht erlaubt. Die Verwaltung muss die Verbindung ändern.",
    ),
    ReasonCode.KIOSK_NOT_ALLOWED: (
        "This function is not available on a shared terminal. Use your own device for it.",
        "Diese Funktion ist an einem gemeinsam genutzten Terminal nicht verfügbar. Nutzen Sie "
        "dafür Ihr eigenes Gerät.",
    ),
    ReasonCode.OFFLINE_NOT_ALLOWED: (
        "This entry cannot be saved while offline. Connect to the network and try again.",
        "Dieser Eintrag kann ohne Netzverbindung nicht gespeichert werden. Verbinden Sie sich und "
        "versuchen Sie es erneut.",
    ),
}

_CHECK: dict[CheckCode, tuple[str, str]] = {
    CheckCode.BUNDLE_INVALID_PATH: (
        "A file path is not allowed (absolute, contains '..' or is not a regular file).",
        "Ein Dateipfad ist nicht erlaubt (absolut, enthält '..' oder ist keine normale Datei).",
    ),
    CheckCode.BUNDLE_SYMLINK: (
        "Symbolic links are not allowed in apps.",
        "Symbolische Links sind in Apps nicht erlaubt.",
    ),
    CheckCode.SIZE_FILE_TOO_LARGE: (
        "This file is larger than allowed.",
        "Diese Datei ist größer als erlaubt.",
    ),
    CheckCode.SIZE_BUNDLE_TOO_LARGE: (
        "The app is larger than allowed in total.",
        "Die App ist insgesamt größer als erlaubt.",
    ),
    CheckCode.SIZE_TOO_MANY_FILES: (
        "The app contains too many files.",
        "Die App enthält zu viele Dateien.",
    ),
    CheckCode.MANIFEST_MISSING: (
        "The app description file papaia-studio.yaml is missing.",
        "Die App-Beschreibung papaia-studio.yaml fehlt.",
    ),
    CheckCode.MANIFEST_INVALID: (
        "The app description contains an error at the marked position.",
        "Die App-Beschreibung enthält an der markierten Stelle einen Fehler.",
    ),
    CheckCode.MANIFEST_PURPOSE_MISSING: (
        "Apps shared beyond yourself need a purpose. Describe briefly what the app is for.",
        "Apps, die Sie mit anderen teilen, brauchen einen Zweck. Beschreiben Sie kurz, wofür die "
        "App da ist.",
    ),
    CheckCode.MANIFEST_RETENTION_MISSING: (
        "The app stores personal data. State how many days the data is kept.",
        "Die App speichert personenbezogene Daten. Geben Sie an, wie viele Tage die Daten "
        "aufbewahrt werden.",
    ),
    CheckCode.MANIFEST_TESTGROUP_TOO_LARGE: (
        "The test group has more members than allowed. Share with the team instead.",
        "Die Testgruppe hat mehr Mitglieder als erlaubt. Teilen Sie die App stattdessen mit dem "
        "Team.",
    ),
    CheckCode.MANIFEST_OVERBROAD_TOOLS: (
        "One permission lists many functions. Request only what the app really uses.",
        "Eine Berechtigung umfasst sehr viele Funktionen. Beantragen Sie nur, was die App "
        "wirklich nutzt.",
    ),
    CheckCode.MANIFEST_DELETE_UNCONSTRAINED: (
        "The app may delete data without any restriction. Add constraints.",
        "Die App darf Daten ohne Einschränkung löschen. Ergänzen Sie Einschränkungen.",
    ),
    CheckCode.MANIFEST_WRITE_UNCONSTRAINED: (
        "The app may change data without any restriction. Consider adding constraints.",
        "Die App darf Daten ohne Einschränkung ändern. Prüfen Sie, ob Einschränkungen sinnvoll "
        "sind.",
    ),
    CheckCode.MANIFEST_ENTRY_MISSING: (
        "The start page of the app is missing.",
        "Die Startseite der App fehlt.",
    ),
    CheckCode.MANIFEST_PROMPT_MISSING: (
        "A declared system prompt file is missing.",
        "Eine angegebene Systemprompt-Datei fehlt.",
    ),
    CheckCode.MANIFEST_EXPECTATIONS_MISSING: (
        "A declared test table is missing.",
        "Eine angegebene Testtabelle fehlt.",
    ),
    CheckCode.MANIFEST_REPORT_RELEVANT_WITHOUT_TESTS: (
        "Report-relevant apps should have test tables with expected results.",
        "Berichtsrelevante Apps sollten Testtabellen mit erwarteten Ergebnissen haben.",
    ),
    CheckCode.MANIFEST_EMPLOYEE_DATA_NOT_AGGREGATED: (
        "Employee data may only be used through aggregated views.",
        "Beschäftigtendaten dürfen nur über zusammenfassende (aggregierte) Sichten genutzt werden.",
    ),
    CheckCode.MANIFEST_PURPOSE_FORBIDDEN: (
        "This purpose is not permitted for employee data under the agreement with the works "
        "council.",
        "Dieser Zweck ist für Beschäftigtendaten nach der Vereinbarung mit dem Betriebsrat nicht "
        "zulässig.",
    ),
    CheckCode.MANIFEST_LEGACY_PASSTHROUGH_FORBIDDEN: (
        "This connection method is not allowed for personal or more sensitive data.",
        "Diese Verbindungsart ist für personenbezogene oder sensiblere Daten nicht erlaubt.",
    ),
    CheckCode.MANIFEST_UNKNOWN_RESOURCE: (
        "The app requests a function or view that is not registered.",
        "Die App beantragt eine Funktion oder Sicht, die nicht registriert ist.",
    ),
    CheckCode.MANIFEST_CONSTRAINT_UNKNOWN_ARGUMENT: (
        "A restriction refers to an input that the function does not have.",
        "Eine Einschränkung bezieht sich auf eine Eingabe, die die Funktion nicht hat.",
    ),
    CheckCode.MANIFEST_LLM_ROUTE_UNAVAILABLE: (
        "No enabled model may process the data this app uses.",
        "Kein freigeschaltetes Modell darf die Daten dieser App verarbeiten.",
    ),
    CheckCode.RISK_TIER: ("Risk tier of this app.", "Risikostufe dieser App."),
    CheckCode.DIFF_REVIEW_REQUIRED: (
        "This version changes what the app can do and needs a review.",
        "Diese Version ändert, was die App kann, und muss geprüft werden.",
    ),
    CheckCode.DIFF_CHANGE: (
        "Change compared to the previous version.",
        "Änderung gegenüber der vorherigen Version.",
    ),
    CheckCode.STORE_DATA_HIDDEN: (
        "Data in this column would no longer be visible in this version. The data stays "
        "stored; keep the column with its type if the app should still show it.",
        "Daten in dieser Spalte wären in dieser Version nicht mehr sichtbar. Die Daten bleiben "
        "gespeichert; behalten Sie die Spalte mit ihrem Typ, wenn die App sie weiter zeigen soll.",
    ),
    CheckCode.STORE_UNREACHABLE: (
        "The app is shared, but only the people responsible for it reach one of its tables. The "
        "others can see or add nothing there. Choose the rights when you submit the app.",
        "Die App ist geteilt, aber eine ihrer Tabellen erreichen nur die Verantwortlichen. Die "
        "anderen können dort nichts sehen oder eintragen. Wählen Sie die Rechte beim Einreichen.",
    ),
    CheckCode.STORE_PERSONAL_UNDECLARED: (
        "The name of this column reads like personal data (a name, e-mail address, phone "
        "number, IBAN, birth date, address, visitor or employee). Fix: mark the column "
        "'personal: true' in the manifest, or give 'not_personal' with the reason why it holds "
        "none. Data about staff belongs in a table of class 'employee'.",
        "Der Name dieser Spalte klingt nach personenbezogenen Daten (Name, E-Mail-Adresse, "
        "Telefonnummer, IBAN, Geburtsdatum, Anschrift, Besucher oder Beschäftigte). Abhilfe: "
        "markieren Sie die Spalte im Manifest mit 'personal: true' oder geben Sie unter "
        "'not_personal' an, warum sie keine enthält. Daten über Beschäftigte gehören in eine "
        "Tabelle der Klasse 'employee'.",
    ),
    CheckCode.SCREENS_INVALID: (
        "The description of the screens (app.screens.json) contains an error, so the app could "
        "not be shown.",
        "Die Beschreibung der Seiten (app.screens.json) enthält einen Fehler; die App ließe sich "
        "nicht anzeigen.",
    ),
    CheckCode.SCREENS_DISPLAY_PERMISSION: (
        "A display app only shows data. It may not ask for a permission beyond reading what its "
        "screens show.",
        "Eine Anzeige-App zeigt nur Daten. Sie darf keine Berechtigung anfordern, die über das "
        "Lesen des Gezeigten hinausgeht.",
    ),
    CheckCode.SCREENS_DISPLAY_EMPTY: (
        "This display shows one of its own tables, which nothing can fill. It will stay empty; "
        "choose company data as the source.",
        "Diese Anzeige zeigt eine eigene Tabelle, die niemand füllen kann. Sie bleibt leer; "
        "wählen Sie Firmendaten als Quelle.",
    ),
    CheckCode.JS_EVAL: (
        "Running code from text (eval) is not allowed.",
        "Code aus Text auszuführen (eval) ist nicht erlaubt.",
    ),
    CheckCode.JS_FUNCTION_CONSTRUCTOR: (
        "Creating functions from text is not allowed.",
        "Funktionen aus Text zu erzeugen ist nicht erlaubt.",
    ),
    CheckCode.JS_DYNAMIC_IMPORT: (
        "Loading code dynamically is not allowed. Use static imports.",
        "Code dynamisch nachzuladen ist nicht erlaubt. Verwenden Sie statische Importe.",
    ),
    CheckCode.JS_DOCUMENT_DOMAIN: (
        "Changing document.domain is not allowed.",
        "document.domain zu ändern ist nicht erlaubt.",
    ),
    CheckCode.JS_SERVICE_WORKER: (
        "Service workers are not allowed in apps.",
        "Service Worker sind in Apps nicht erlaubt.",
    ),
    CheckCode.JS_STRING_TIMER: (
        "Timers with code as text are not allowed. Pass a function instead.",
        "Timer mit Code als Text sind nicht erlaubt. Übergeben Sie stattdessen eine Funktion.",
    ),
    CheckCode.JS_NETWORK_API: (
        "Apps cannot make network requests. Use the platform SDK to read data.",
        "Apps können keine Netzwerkanfragen stellen. Nutzen Sie zum Lesen von Daten das "
        "Plattform-SDK.",
    ),
    CheckCode.JS_BROWSER_STORAGE: (
        "Browser storage does not work in apps. Use the app store of the SDK.",
        "Browser-Speicher funktioniert in Apps nicht. Nutzen Sie den App-Speicher des SDK.",
    ),
    CheckCode.JS_WASM: (
        "WebAssembly is not supported in static apps.",
        "WebAssembly wird in statischen Apps nicht unterstützt.",
    ),
    CheckCode.JS_WINDOW_OPEN: (
        "Apps cannot open windows. Use studio.ui.openLink() for external links.",
        "Apps können keine Fenster öffnen. Nutzen Sie studio.ui.openLink() für externe Links.",
    ),
    CheckCode.JS_REALM_ACCESS: (
        "Nested frames, workers and document.write are not available in apps.",
        "Eingebettete Rahmen, Worker und document.write stehen in Apps nicht zur Verfügung.",
    ),
    CheckCode.JS_DYNAMIC_GLOBAL: (
        "Computed access to window, document or navigator hides which browser features "
        "the app uses. Name the property directly.",
        "Berechneter Zugriff auf window, document oder navigator verschleiert, welche "
        "Browserfunktionen die App nutzt. Nennen Sie die Eigenschaft direkt.",
    ),
    CheckCode.JS_OBFUSCATION: (
        "This code looks obfuscated. Reviewers must be able to read what an app does.",
        "Dieser Code wirkt verschleiert. Prüfende müssen nachvollziehen können, was eine App tut.",
    ),
    CheckCode.JS_PRINT: (
        "Printing is not available in apps. Offer a PDF export through the SDK instead.",
        "Drucken steht in Apps nicht zur Verfügung. Bieten Sie stattdessen einen PDF-Export "
        "über das SDK an.",
    ),
    CheckCode.JS_NAVIGATION: (
        "Apps cannot navigate their frame or the page. Use studio.ui.navigate() for "
        "views inside the app and studio.ui.openLink() for external links.",
        "Apps können weder ihren Rahmen noch die Seite navigieren. Nutzen Sie "
        "studio.ui.navigate() für Ansichten in der App und studio.ui.openLink() für "
        "externe Links.",
    ),
    CheckCode.HTML_INLINE_SCRIPT: (
        "Inline scripts are not executed. Move the code into a .js file.",
        "Eingebettete Skripte werden nicht ausgeführt. Verschieben Sie den Code in eine .js-Datei.",
    ),
    CheckCode.HTML_INLINE_HANDLER: (
        "Event handler attributes (onclick and similar) are not executed. Register handlers in a "
        ".js file.",
        "Ereignis-Attribute (onclick und ähnliche) werden nicht ausgeführt. Registrieren Sie "
        "Handler in einer .js-Datei.",
    ),
    CheckCode.HTML_JAVASCRIPT_URL: (
        "javascript: links are not allowed.",
        "javascript:-Links sind nicht erlaubt.",
    ),
    CheckCode.HTML_FORM_EXTERNAL_ACTION: (
        "Forms must not send data to external addresses. Save data with the SDK.",
        "Formulare dürfen keine Daten an externe Adressen senden. Speichern Sie Daten mit dem SDK.",
    ),
    CheckCode.HTML_PASSWORD_INPUT: (
        "Apps must never ask for passwords. Sign-in is handled by the platform.",
        "Apps dürfen niemals nach Passwörtern fragen. Die Anmeldung übernimmt die Plattform.",
    ),
    CheckCode.HTML_LOGIN_FORM: (
        "This looks like a sign-in form. Apps must not imitate sign-in pages.",
        "Das sieht aus wie ein Anmeldeformular. Apps dürfen keine Anmeldeseiten nachbilden.",
    ),
    CheckCode.HTML_META_REFRESH: (
        "Automatic redirects are not allowed.",
        "Automatische Weiterleitungen sind nicht erlaubt.",
    ),
    CheckCode.HTML_BASE_TAG: (
        "The <base> element is not supported.",
        "Das <base>-Element wird nicht unterstützt.",
    ),
    CheckCode.HTML_EMBEDDED_FRAME: (
        "Embedded frames and objects are not allowed in apps.",
        "Eingebettete Rahmen und Objekte sind in Apps nicht erlaubt.",
    ),
    CheckCode.HTML_LINK_TARGET: (
        "Links cannot open new windows or downloads in apps. Use studio.ui.openLink() "
        "or an export.",
        "Links können in Apps keine neuen Fenster oder Downloads öffnen. Nutzen Sie "
        "studio.ui.openLink() oder einen Export.",
    ),
    CheckCode.URL_EXTERNAL: (
        "Apps cannot load anything from external addresses. Put the file into the app.",
        "Apps können nichts von externen Adressen laden. Legen Sie die Datei in die App.",
    ),
    CheckCode.URL_EXTERNAL_LINK: (
        "This link leads to an external website. Check that it is intended.",
        "Dieser Link führt zu einer externen Website. Prüfen Sie, ob das gewollt ist.",
    ),
    CheckCode.BLOB_BASE64: (
        "A large piece of encoded data was found. Store files as separate files.",
        "Ein großer Abschnitt codierter Daten wurde gefunden. Legen Sie Dateien als eigene "
        "Dateien ab.",
    ),
    CheckCode.BLOB_BASE64_LARGE: (
        "A very large piece of encoded data was found. This is not allowed.",
        "Ein sehr großer Abschnitt codierter Daten wurde gefunden. Das ist nicht erlaubt.",
    ),
    CheckCode.SECRET_PATTERN: (
        "A credential (key or token) was found. Remove it and have it revoked.",
        "Ein Zugangsschlüssel (Key oder Token) wurde gefunden. Entfernen Sie ihn und lassen Sie "
        "ihn sperren.",
    ),
    CheckCode.SECRET_ASSIGNMENT: (
        "This looks like a password or key in the code. Apps never need credentials.",
        "Das sieht aus wie ein Passwort oder Schlüssel im Code. Apps brauchen nie Zugangsdaten.",
    ),
    CheckCode.SECRET_HIGH_ENTROPY: (
        "This value looks random and could be a key. Check it.",
        "Dieser Wert sieht zufällig aus und könnte ein Schlüssel sein. Bitte prüfen.",
    ),
    CheckCode.SECRET_URL_CREDENTIALS: (
        "An address contains a user name and password. Remove them.",
        "Eine Adresse enthält Benutzername und Passwort. Entfernen Sie diese.",
    ),
    CheckCode.SECRET_SENSITIVE_FILE: (
        "This file typically contains credentials and must not be part of an app.",
        "Diese Datei enthält typischerweise Zugangsdaten und darf nicht Teil einer App sein.",
    ),
    CheckCode.FIXTURE_EMAIL: (
        "Test data contains a real-looking e-mail address. Use addresses under example.com.",
        "Testdaten enthalten eine echt wirkende E-Mail-Adresse. Verwenden Sie Adressen unter "
        "example.com.",
    ),
    CheckCode.FIXTURE_IBAN: (
        "Test data contains a valid bank account number. Use invented data.",
        "Testdaten enthalten eine gültige Kontonummer (IBAN). Verwenden Sie erfundene Daten.",
    ),
    CheckCode.FIXTURE_PHONE: (
        "Test data contains a phone number. Use invented data.",
        "Testdaten enthalten eine Telefonnummer. Verwenden Sie erfundene Daten.",
    ),
    CheckCode.FIXTURE_BIRTHDATE: (
        "Test data contains a date of birth. Use invented data.",
        "Testdaten enthalten ein Geburtsdatum. Verwenden Sie erfundene Daten.",
    ),
    CheckCode.DEPENDENCY_NO_LOCKFILE: (
        "The app contains libraries but no lockfile. Add package-lock.json.",
        "Die App enthält Bibliotheken, aber keine Lockdatei. Ergänzen Sie package-lock.json.",
    ),
    CheckCode.DEPENDENCY_LOCKFILE_INVALID: (
        "The lockfile cannot be read.",
        "Die Lockdatei kann nicht gelesen werden.",
    ),
    CheckCode.DEPENDENCY_NOT_ALLOWLISTED: (
        "A library is not enabled for apps. Choose an enabled one or ask for it to be enabled.",
        "Eine Bibliothek ist für Apps nicht freigeschaltet. Wählen Sie eine freigeschaltete oder "
        "beantragen Sie die Freischaltung.",
    ),
    CheckCode.DEPENDENCY_UNTRUSTED_SOURCE: (
        "A library comes from an untrusted source.",
        "Eine Bibliothek stammt aus einer nicht vertrauenswürdigen Quelle.",
    ),
    CheckCode.DEPENDENCY_MISSING_INTEGRITY: (
        "A library has no integrity checksum in the lockfile.",
        "Für eine Bibliothek fehlt die Prüfsumme in der Lockdatei.",
    ),
    CheckCode.DEPENDENCY_ALLOWLIST_NOT_CONFIGURED: (
        "No library allowlist is configured; libraries were not checked against it.",
        "Es ist keine Liste erlaubter Bibliotheken eingerichtet; sie wurden nicht dagegen geprüft.",
    ),
    CheckCode.LICENSE_FORBIDDEN: (
        "A library has a licence that is not allowed.",
        "Eine Bibliothek hat eine Lizenz, die nicht erlaubt ist.",
    ),
    CheckCode.LICENSE_REVIEW: (
        "A library has a licence with conditions that need to be checked.",
        "Eine Bibliothek hat eine Lizenz mit Bedingungen, die geprüft werden müssen.",
    ),
    CheckCode.LICENSE_UNKNOWN: (
        "The licence of a library is unknown.",
        "Die Lizenz einer Bibliothek ist unbekannt.",
    ),
    CheckCode.JS_INNER_HTML: (
        "This code writes HTML from a string. Browsers refuse this inside apps (Trusted Types), so "
        "it will fail at run time. Build elements with `document.createElement` and set "
        "`textContent`.",
        "Dieser Code schreibt HTML aus einer Zeichenkette. Browser blockieren das in Apps (Trusted "
        "Types), daher schlägt es zur Laufzeit fehl. Erzeugen Sie Elemente mit "
        "`document.createElement` und setzen Sie `textContent`.",
    ),
    CheckCode.IMPORT_MANIFEST_GENERATED: (
        "The upload had no papaia-studio.yaml, so a minimal one was written: the app stays private "
        "and declares no data access yet.",
        "Der Upload enthielt keine papaia-studio.yaml, daher wurde eine minimale angelegt: Die App "
        "bleibt privat und meldet noch keinen Datenzugriff an.",
    ),
    CheckCode.IMPORT_SINGLE_HTML: (
        "The upload was a single HTML file. It was saved as index.html.",
        "Der Upload bestand aus einer einzelnen HTML-Datei. Sie wurde als index.html gespeichert.",
    ),
    CheckCode.IMPORT_DROPPED: (
        "Some folders were left out of the upload (.git, node_modules, __MACOSX). Apps do not need "
        "them.",
        "Einige Ordner wurden beim Upload ausgelassen (.git, node_modules, __MACOSX). Apps "
        "benötigen sie nicht.",
    ),
    CheckCode.DEPENDENCY_VETTED_LIBRARY: (
        "This file is an unchanged copy of a vetted library. It is allowed and was not scanned "
        "again.",
        "Diese Datei ist eine unveränderte Kopie einer geprüften Bibliothek. Sie ist erlaubt und "
        "wurde nicht erneut untersucht.",
    ),
    CheckCode.DEPENDENCY_VETTED_HASH_MISMATCH: (
        "This file is in the folder of a vetted library but differs from the vetted copy. Replace "
        "it with the unchanged file, or move your own code out of the vendor folder.",
        "Diese Datei liegt im Ordner einer geprüften Bibliothek, weicht aber von der geprüften "
        "Kopie ab. Ersetzen Sie sie durch die unveränderte Datei oder verschieben Sie eigenen Code "
        "aus dem vendor-Ordner.",
    ),
    CheckCode.RISK_TIER_BLOCKED: (
        "Apps of this risk tier are not possible with your organisation's profile. Use less "
        "sensitive data or ask the administration.",
        "Apps dieser Risikostufe sind mit dem Profil Ihrer Organisation nicht möglich. Nutzen Sie "
        "weniger sensible Daten oder wenden Sie sich an die Verwaltung.",
    ),
    CheckCode.MANIFEST_OFFLINE_CLASS_TOO_HIGH: (
        "A table marked for offline use holds data too sensitive to be kept on a device. Remove it "
        "from the offline list or store less sensitive data in it.",
        "Eine für die Offline-Nutzung markierte Tabelle enthält Daten, die zu sensibel für die "
        "Speicherung auf einem Gerät sind. Nehmen Sie sie aus der Offline-Liste oder speichern Sie "
        "weniger sensible Daten darin.",
    ),
    CheckCode.MANIFEST_ASSISTANT_CLASS_TOO_HIGH: (
        "A query offered to Assistant returns data more sensitive than your organisation allows "
        "for Assistant. Offer fewer columns or a less sensitive source.",
        "Eine für Assistant bereitgestellte Abfrage liefert sensiblere Daten, als Ihre "
        "Organisation für Assistant erlaubt. Stellen Sie weniger Spalten oder eine weniger "
        "sensible Quelle bereit.",
    ),
    CheckCode.MANIFEST_ASSISTANT_PERSONAL_DATA: (
        "A query offered to Assistant returns personal data. Assistant answers it only in a "
        "direct conversation, and the review takes longer.",
        "Eine für Assistant bereitgestellte Abfrage liefert personenbezogene Daten. Assistant "
        "beantwortet sie nur im Direktgespräch, und die Prüfung dauert länger.",
    ),
    CheckCode.MANIFEST_ASSISTANT_NO_EXAMPLES: (
        "A query offered to Assistant has no example phrases. Without them Assistant rarely "
        "finds it.",
        "Eine für Assistant bereitgestellte Abfrage hat keine Beispielsätze. Ohne sie findet "
        "Assistant sie selten.",
    ),
    CheckCode.MANIFEST_ASSISTANT_SUMMARY_CLASS: (
        "The group summary of a query names a column above internal data. In a group room the "
        "summary also reaches members who may not see the rows.",
        "Die Zusammenfassung für Gruppenräume nennt eine Spalte mit Daten über „intern“. Im "
        "Gruppenraum sehen die Zusammenfassung auch Mitglieder, die die Zeilen nicht sehen dürfen.",
    ),
    CheckCode.MANIFEST_MEDIA_CLASS_MISSING: (
        "The permission for photos or speech has no data class. State how sensitive the photos or "
        "spoken words are.",
        "Für die Berechtigung für Fotos oder Sprache fehlt die Datenklasse. Geben Sie an, wie "
        "sensibel die Fotos oder gesprochenen Worte sind.",
    ),
}

#: Configuration-document problems (``connector.*``), shared by CLI and server.
_CONFIG: dict[str, tuple[str, str]] = {
    "connector.collections_removed": (
        "`collections` is no longer supported: it never restricted anything. Use "
        "`document_classification` (release 0.2) or keep HR and health documents out of "
        "connected sources.",
        "`collections` wird nicht mehr unterstützt: Es hat nie etwas eingeschränkt. Nutzen Sie "
        "`document_classification` (Release 0.2) oder halten Sie Personal- und "
        "Gesundheitsdokumente aus verbundenen Quellen heraus.",
    ),
    "connector.knowledge_source_invalid": (
        "The knowledge source id may only contain lower-case letters, digits, dots, dashes and "
        "underscores.",
        "Die Kennung der Wissensquelle darf nur Kleinbuchstaben, Ziffern, Punkte, Bindestriche und "
        "Unterstriche enthalten.",
    ),
    "connector.passthrough_to_flow_refused": (
        "This integration reaches the MCP paths of the module Flow. Use token_exchange to the "
        "audience of Flow instead of legacy_passthrough.",
        "Diese Anbindung erreicht die MCP-Pfade des Moduls Flow. Verwenden Sie "
        "token_exchange auf dessen Zielgruppe statt legacy_passthrough.",
    ),
    "connector.context_assertion_invalid": (
        "The app context setting must be either off or send.",
        "Die Einstellung für den App-Kontext muss off oder send sein.",
    ),
    "connector.document_classification_invalid": (
        "The document classification rules are incomplete or invalid. Check functions, attribute "
        "and rules.",
        "Die Regeln zur Dokumentklassifizierung sind unvollständig oder ungültig. Prüfen Sie "
        "Funktionen, Attribut und Regeln.",
    ),
}
CONFIG_MESSAGE_KEYS: Final = frozenset(_CONFIG)

#: Review and submission answers that name the next step (``review.*``,
#: ``release.*``; S-14 Nr. 2 and 4).
_REVIEW: dict[str, tuple[str, str]] = {
    # STUDIO-REVIEW-001 (alias of PK-REVIEW-SELF): only while four eyes are on.
    "review.self": (
        "You cannot review your own version. Nothing was changed. Ask a second person with "
        "the Studio reviewer role for the review.",
        "Sie können Ihre eigene Version nicht prüfen. Es wurde nichts geändert. Bitten Sie "
        "eine zweite Person mit der Rolle Studio-Prüfer um die Prüfung.",
    ),
    # STUDIO-DEPUTY-001 (GV-18): wording fixed by the specification.
    "release.deputy_required": (
        "A deputy is missing. Apps and workflows that write, send or delete need a deputy "
        "who is responsible while you are away; without one they cannot be submitted. Enter "
        "an active person other than yourself under “Responsibility”.",
        "Eine Vertretung fehlt. Apps und Abläufe, die schreiben, senden oder löschen, brauchen "
        "eine Vertretung, die bei Ihrer Abwesenheit verantwortlich ist; ohne sie kann nicht "
        "eingereicht werden. Tragen Sie unter „Verantwortung“ eine aktive Person ein, "
        "die nicht Sie selbst sind.",
    ),
}
REVIEW_MESSAGE_KEYS: Final = frozenset(_REVIEW)

#: Refusals of external builder clients (preset ``builder_clients_enabled``, registrations).
_BUILDER_CLIENTS: dict[str, tuple[str, str]] = {
    "builder_clients.off": (
        "Building apps from chat clients and other external programs is switched off in your "
        "organisation. Build in the papaia Studio console, or ask the administrators.",
        "Das Bauen von Apps aus Chat-Clients und anderen externen Programmen ist in Ihrer "
        "Organisation ausgeschaltet. Bauen Sie in der Konsole von papaia Studio, oder fragen "
        "Sie die Verwaltung.",
    ),
    "builder_clients.client_off": (
        "The administrators have switched off building apps from this program. Build in the "
        "papaia Studio console, or ask the administrators.",
        "Die Verwaltung hat das Bauen von Apps aus diesem Programm ausgeschaltet. Bauen Sie in "
        "der Konsole von papaia Studio, oder fragen Sie die Verwaltung.",
    ),
    "builder_clients.unknown": (
        "papaia Studio cannot check right now whether building apps from external programs is "
        "allowed. Please try again in a moment.",
        "papaia Studio kann gerade nicht feststellen, ob das Bauen von Apps aus externen "
        "Programmen erlaubt ist. Bitte versuchen Sie es gleich noch einmal.",
    ),
}


#: ``preset.floor.<field>``: why a floor exists; shown as "always on" (C6).
_PRESET_FLOORS: dict[str, tuple[str, str]] = {
    "llm_routing": (
        "Personal data is never processed outside the EU, and special categories and professional "
        "secrets only on your own systems. More sensitive data never gets more locations.",
        "Personenbezogene Daten werden nie außerhalb der EU verarbeitet, besondere Kategorien und "
        "Berufsgeheimnisse nur auf eigenen Systemen. Sensiblere Daten erhalten nie mehr Standorte.",
    ),
    "export_rules": (
        "More sensitive data never gets a more generous export rule than less sensitive data.",
        "Sensiblere Daten erhalten nie eine großzügigere Exportregel als weniger sensible Daten.",
    ),
    "testgroup_max": (
        "A test group can never be larger than the audience from which a review is required.",
        "Eine Testgruppe kann nie größer sein als die Zielgruppe, ab der eine Prüfung nötig ist.",
    ),
    "review_matrix": (
        "Critical apps always need the data owner and the data protection officer; the lowest "
        "tier is never reviewed.",
        "Kritische Apps brauchen immer die verantwortliche Stelle und die Datenschutzbeauftragte "
        "Person; die niedrigste Stufe wird nie geprüft.",
    ),
    "post_review": (
        "Critical apps are always reviewed before they are activated, never afterwards.",
        "Kritische Apps werden immer vor dem Livegang geprüft, nie erst danach.",
    ),
    "works_council.forbidden": (
        "Ranking, scoring and automated evaluation of employees are always forbidden.",
        "Ranking, Scoring und automatisierte Bewertung von Beschäftigten sind immer verboten.",
    ),
    "works_council.objection_period_days": (
        "When a works council takes part, it has at least seven days to object.",
        "Wenn ein Betriebsrat beteiligt ist, hat er mindestens sieben Tage für einen Einspruch.",
    ),
    "k_min": (
        "Aggregated results always cover at least five people.",
        "Aggregierte Ergebnisse umfassen immer mindestens fünf Personen.",
    ),
    "employee_data_views_only": (
        "Employee data reaches apps only through aggregating data views.",
        "Beschäftigtendaten erreichen Apps nur über aggregierende Datensichten.",
    ),
    "role_minimums": (
        "At least one administrator and one person who can switch apps off are always required.",
        "Mindestens eine Administratorin oder ein Administrator und eine Person, die Apps "
        "abschalten kann, sind immer erforderlich.",
    ),
    "recertification_months": (
        "When critical apps are allowed, they are confirmed again at regular intervals.",
        "Wenn kritische Apps erlaubt sind, werden sie in regelmäßigen Abständen erneut bestätigt.",
    ),
    "ui_hidden_areas": (
        "The access simulator and the switches that stop apps can never be hidden.",
        "Der Zugriffssimulator und die Schalter zum Abschalten von Apps können nie ausgeblendet "
        "werden.",
    ),
    "service_view_max_class": (
        "Data read with the platform's rights is never more sensitive than confidential.",
        "Mit den Rechten der Plattform gelesene Daten sind nie sensibler als vertraulich.",
    ),
    "offline_max_class": (
        "Entries kept on a device while offline are never more sensitive than internal.",
        "Offline auf einem Gerät gehaltene Einträge sind nie sensibler als intern.",
    ),
    "assistant_max_class": (
        "Assistant never receives data more sensitive than personal data.",
        "Assistant erhält nie sensiblere Daten als personenbezogene.",
    ),
    "kiosk_max_idle_seconds": (
        "Shared terminals sign out after at most ten minutes without use, and never sooner than "
        "after 30 seconds.",
        "Gemeinsam genutzte Terminals melden spätestens nach zehn Minuten ohne Nutzung ab, und nie "
        "früher als nach 30 Sekunden.",
    ),
    "mail_external_max_class": (
        "Mail to addresses outside the organisation never carries data above partner contacts.",
        "E-Mails an Adressen außerhalb der Organisation enthalten nie Daten oberhalb von "
        "Partnerkontakten.",
    ),
    "egress_max_class": (
        "Workflows and webhooks never receive special-category or professional-secret data; at "
        "most confidential.",
        "Abläufe und Webhooks erhalten nie besondere Kategorien oder Berufsgeheimnisse; "
        "höchstens vertrauliche Daten.",
    ),
}
PRESET_FLOOR_FIELDS: Final = frozenset(_PRESET_FLOORS)

#: ``preset.help.<field>``: one sentence per field for the policy editor.
_PRESET_HELP: dict[str, tuple[str, str]] = {
    "name": (
        "Short technical name of the rule set (lower-case letters, digits, dashes).",
        "Kurzer technischer Name des Regelwerks (Kleinbuchstaben, Ziffern, Bindestriche).",
    ),
    "description": (
        "What this rule set is for, in one or two sentences.",
        "Wofür dieses Regelwerk gedacht ist, in ein oder zwei Sätzen.",
    ),
    "size_profile": (
        "The organisation size this rule set is designed for.",
        "Die Organisationsgröße, für die dieses Regelwerk gedacht ist.",
    ),
    "visible_classes": (
        "Data classes that appear in forms and selection lists.",
        "Datenklassen, die in Formularen und Auswahllisten erscheinen.",
    ),
    "llm_routing": (
        "Where models may process data of each class.",
        "Wo Modelle Daten der jeweiligen Klasse verarbeiten dürfen.",
    ),
    "export_rules": (
        "Whether data of each class may be exported, only aggregated, or not at all.",
        "Ob Daten der jeweiligen Klasse exportiert werden dürfen, nur aggregiert oder gar nicht.",
    ),
    "egress_max_class": (
        "Most sensitive class that may be sent to approved external targets.",
        "Sensibelste Klasse, die an freigegebene externe Ziele gesendet werden darf.",
    ),
    "mail_external_max_class": (
        "Most sensitive class that may be mailed to addresses outside the organisation.",
        "Sensibelste Klasse, die an Adressen außerhalb der Organisation gemailt werden darf.",
    ),
    "max_tier": (
        "Highest risk tier an app may reach; apps above it cannot be released.",
        "Höchste Risikostufe, die eine App erreichen darf; darüber kann sie nicht freigegeben "
        "werden.",
    ),
    "review_matrix": (
        "Who approves releases of each risk tier, and within how many working days.",
        "Wer Versionen der jeweiligen Risikostufe freigibt und innerhalb wie vieler Arbeitstage.",
    ),
    "review_sample_rate": (
        "Share of unchanged releases that are reviewed afterwards as a sample.",
        "Anteil unveränderter Versionen, die nachträglich stichprobenartig geprüft werden.",
    ),
    "report_relevant_sample_rate": (
        "Share of releases of report-relevant apps that are reviewed afterwards (always all).",
        "Anteil der Versionen berichtsrelevanter Apps, die nachträglich geprüft werden (immer "
        "alle).",
    ),
    "review_fallback": (
        "Who is told, and after how many working days, when a review is overdue.",
        "Wer nach wie vielen Arbeitstagen informiert wird, wenn eine Prüfung überfällig ist.",
    ),
    "testgroup_max": (
        "Largest number of people in a test group.",
        "Größte Anzahl von Personen in einer Testgruppe.",
    ),
    "reach_review_threshold": (
        "Audience size from which a release always needs a review.",
        "Größe der Zielgruppe, ab der eine Version immer geprüft werden muss.",
    ),
    "qualification": (
        "How qualification levels are earned and how long they stay valid.",
        "Wie Qualifikationsstufen erworben werden und wie lange sie gültig bleiben.",
    ),
    "post_review": (
        "Whether apps of some tiers may be activated first and be reviewed within a few days.",
        "Ob Apps mancher Stufen zuerst live gehen und innerhalb weniger Tage geprüft werden "
        "dürfen.",
    ),
    "recertification_months": (
        "How often apps of each tier are confirmed again by their owners.",
        "Wie oft Apps der jeweiligen Stufe von ihren Verantwortlichen erneut bestätigt werden.",
    ),
    "required_fields_from_team": (
        "Which governance details a team must fill in before sharing an app.",
        "Welche Angaben ein Team ausfüllen muss, bevor es eine App teilt.",
    ),
    "role_minimums": (
        "How many people must hold each important role.",
        "Wie viele Personen die jeweils wichtige Rolle mindestens innehaben müssen.",
    ),
    "works_council": (
        "Whether a works council takes part, and which purposes are agreed, decided case by case "
        "or forbidden.",
        "Ob ein Betriebsrat beteiligt ist und welche Zwecke vereinbart, im Einzelfall entschieden "
        "oder verboten sind.",
    ),
    "k_min": (
        "Smallest group of people an aggregated result may describe.",
        "Kleinste Personengruppe, die ein aggregiertes Ergebnis beschreiben darf.",
    ),
    "employee_data_views_only": (
        "Employee data is only available through aggregating data views.",
        "Beschäftigtendaten sind nur über aggregierende Datensichten verfügbar.",
    ),
    "service_view_max_class": (
        "Most sensitive class a data view may read with the platform's own rights.",
        "Sensibelste Klasse, die eine Datensicht mit den eigenen Rechten der Plattform lesen darf.",
    ),
    "offline_max_class": (
        "Most sensitive class an app may queue on a device while offline.",
        "Sensibelste Klasse, die eine App offline auf einem Gerät zwischenspeichern darf.",
    ),
    "assistant_max_class": (
        "Most sensitive class an app may answer to Assistant (chat and mail).",
        "Sensibelste Klasse, die eine App Assistant (Chat und Mail) beantworten darf.",
    ),
    "kiosk_max_idle_seconds": (
        "Longest idle time before a shared terminal signs the person out.",
        "Längste Leerlaufzeit, bevor ein gemeinsam genutztes Terminal die Person abmeldet.",
    ),
    "builder_clients_enabled": (
        "Whether people may build apps from chat clients and other external builders.",
        "Ob Apps aus Chat-Clients und anderen externen Programmen gebaut werden dürfen.",
    ),
    "ui_hidden_areas": (
        "Administration areas hidden from the navigation; the rules still apply.",
        "Bereiche der Verwaltung, die in der Navigation ausgeblendet werden; die Regeln gelten "
        "weiter.",
    ),
}
PRESET_HELP_FIELDS: Final = frozenset(_PRESET_HELP)

_PRESET_INVALID = (
    "This rule set is incomplete or contains a value that is not allowed.",
    "Dieses Regelwerk ist unvollständig oder enthält einen unzulässigen Wert.",
)

#: ``fix.<code>.title`` and ``fix.<code>.explain`` for findings with a fix hint (M5).
_FIX: dict[CheckCode, tuple[tuple[str, str], tuple[str, str]]] = {
    CheckCode.HTML_INLINE_SCRIPT: (
        ("Move inline script to a file", "Eingebettetes Skript in eine Datei verschieben"),
        (
            "Apps may only load scripts from their own files. The script is moved to a new file "
            "and loaded with a script element.",
            "Apps dürfen Skripte nur aus eigenen Dateien laden. Das Skript wird in eine neue Datei "
            "verschoben und über ein script-Element geladen.",
        ),
    ),
    CheckCode.HTML_INLINE_HANDLER: (
        ("Replace inline event handler", "Eingebetteten Event-Handler ersetzen"),
        (
            "Attributes such as onclick are blocked. Give the element an id and attach the handler "
            "in your script with addEventListener.",
            "Attribute wie onclick werden blockiert. Geben Sie dem Element eine id und hängen Sie "
            "den Handler im Skript mit addEventListener an.",
        ),
    ),
    CheckCode.URL_EXTERNAL: (
        ("Use a local copy instead of an external file", "Lokale Kopie statt externer Datei"),
        (
            "Apps cannot load anything from the internet. Vetted libraries are copied into the "
            "vendor folder automatically; other files must be downloaded, added to the app and "
            "listed in the lockfile.",
            "Apps können nichts aus dem Internet laden. Geprüfte Bibliotheken werden automatisch "
            "in den vendor-Ordner kopiert; andere Dateien müssen heruntergeladen, der App "
            "hinzugefügt und in der Lockdatei eingetragen werden.",
        ),
    ),
    CheckCode.JS_NETWORK_API: (
        ("Load data through the platform", "Daten über die Plattform laden"),
        (
            "Apps cannot call the network themselves. Ask the administration for a data view or "
            "integration from the catalog and use studio.data.view or studio.data.call.",
            "Apps können das Netz nicht selbst aufrufen. Bitten Sie die Verwaltung um eine "
            "Datensicht oder eine Anbindung aus dem Katalog und nutzen Sie studio.data.view oder "
            "studio.data.call.",
        ),
    ),
    CheckCode.JS_INNER_HTML: (
        ("Build elements instead of HTML strings", "Elemente statt HTML-Zeichenketten erzeugen"),
        (
            "Plain text is set with textContent. For markup, create elements with "
            "document.createElement and append them.",
            "Reiner Text wird mit textContent gesetzt. Für Struktur erzeugen Sie Elemente mit "
            "document.createElement und hängen sie an.",
        ),
    ),
    CheckCode.JS_BROWSER_STORAGE: (
        ("Store data in the app store", "Daten im App-Speicher ablegen"),
        (
            "Browser storage is not available inside apps. Declare a table under spec.store and "
            "use studio.store.",
            "Browser-Speicher ist in Apps nicht verfügbar. Legen Sie unter spec.store eine Tabelle "
            "an und nutzen Sie studio.store.",
        ),
    ),
    CheckCode.MANIFEST_MISSING: (
        ("Add a minimal manifest", "Minimales Manifest anlegen"),
        (
            "Every app needs papaia-studio.yaml. A minimal manifest keeps the app private and "
            "declares no data access.",
            "Jede App braucht eine papaia-studio.yaml. Ein minimales Manifest hält die App privat "
            "und meldet keinen Datenzugriff an.",
        ),
    ),
    CheckCode.IMPORT_MANIFEST_GENERATED: (
        ("Review the generated manifest", "Erzeugtes Manifest prüfen"),
        (
            "Add a purpose and declare the data the app needs before you share it.",
            "Ergänzen Sie einen Zweck und melden Sie die benötigten Daten an, bevor Sie die App "
            "teilen.",
        ),
    ),
    CheckCode.IMPORT_SINGLE_HTML: (
        ("Nothing to do", "Nichts zu tun"),
        (
            "The single HTML file is the entry page of the app.",
            "Die einzelne HTML-Datei ist die Startseite der App.",
        ),
    ),
    CheckCode.DEPENDENCY_VETTED_LIBRARY: (
        ("Nothing to do", "Nichts zu tun"),
        (
            "Vetted libraries are allowed as long as the files stay unchanged.",
            "Geprüfte Bibliotheken sind erlaubt, solange die Dateien unverändert bleiben.",
        ),
    ),
    CheckCode.DEPENDENCY_VETTED_HASH_MISMATCH: (
        ("Restore the vetted file", "Geprüfte Datei wiederherstellen"),
        (
            "Copy the unchanged file from the list of vetted libraries, or move your own code out "
            "of the vendor folder.",
            "Kopieren Sie die unveränderte Datei aus der Liste geprüfter Bibliotheken oder "
            "verschieben Sie eigenen Code aus dem vendor-Ordner.",
        ),
    ),
    CheckCode.RISK_TIER_BLOCKED: (
        ("Reduce the risk tier", "Risikostufe senken"),
        (
            "Use aggregated or less sensitive data, or ask the administration whether a different "
            "profile is appropriate.",
            "Nutzen Sie aggregierte oder weniger sensible Daten oder fragen Sie die "
            "Verwaltung, ob ein anderes Profil passt.",
        ),
    ),
    CheckCode.MANIFEST_OFFLINE_CLASS_TOO_HIGH: (
        ("Keep sensitive tables online", "Sensible Tabellen online halten"),
        (
            "Remove the table from spec.offline, or split off the fields that need offline use "
            "into a table with internal data.",
            "Entfernen Sie die Tabelle aus spec.offline oder lagern Sie die offline benötigten "
            "Felder in eine Tabelle mit internen Daten aus.",
        ),
    ),
    CheckCode.STORE_PERSONAL_UNDECLARED: (
        (
            "Say whether the column holds personal data",
            "Angeben, ob die Spalte Personendaten enthält",
        ),
        (
            "Mark the column personal: true, or give not_personal with the reason why it holds "
            "none. Put data about staff in a table of class employee.",
            "Markieren Sie die Spalte mit personal: true oder geben Sie unter not_personal an, "
            "warum sie keine enthält. Daten über Beschäftigte gehören in eine Tabelle der Klasse "
            "employee.",
        ),
    ),
    CheckCode.MANIFEST_ASSISTANT_CLASS_TOO_HIGH: (
        ("Offer less sensitive answers", "Weniger sensible Antworten bereitstellen"),
        (
            "Remove sensitive columns from the query in spec.assistant, or remove the query.",
            "Entfernen Sie sensible Spalten aus der Abfrage in spec.assistant oder nehmen Sie die "
            "Abfrage heraus.",
        ),
    ),
    CheckCode.MANIFEST_ASSISTANT_PERSONAL_DATA: (
        ("Check the columns", "Spalten prüfen"),
        (
            "Offer only the columns a colleague needs in a chat answer; leave names and contact "
            "details out where you can.",
            "Stellen Sie nur die Spalten bereit, die eine Kollegin in einer Chat-Antwort braucht; "
            "lassen Sie Namen und Kontaktdaten weg, wo es geht.",
        ),
    ),
    CheckCode.MANIFEST_ASSISTANT_NO_EXAMPLES: (
        ("Add example phrases", "Beispielsätze ergänzen"),
        (
            "Add two or three sentences in German and English that people would say, for example "
            '"Which defects are open?".',
            "Ergänzen Sie zwei oder drei Sätze auf Deutsch und Englisch, die Menschen sagen "
            "würden, zum Beispiel „Welche Mängel sind offen?“.",
        ),
    ),
    CheckCode.MANIFEST_ASSISTANT_SUMMARY_CLASS: (
        ("Name only harmless columns", "Nur unbedenkliche Spalten nennen"),
        (
            "Keep only columns such as a place or a state in group_summary, or remove the "
            "summary: group rooms then get only a link to the app.",
            "Lassen Sie in group_summary nur Spalten wie einen Ort oder einen Status stehen, oder "
            "entfernen Sie die Zusammenfassung: Gruppenräume bekommen dann nur einen Link zur App.",
        ),
    ),
    CheckCode.MANIFEST_MEDIA_CLASS_MISSING: (
        ("State the class of photos or speech", "Klasse der Fotos oder der Sprache angeben"),
        (
            "Add class to the media permission, for example internal for photos of machines, or "
            "personal when people may be visible or are spoken about.",
            "Ergänzen Sie class in der Medien-Berechtigung, zum Beispiel internal für Fotos von "
            "Maschinen oder personal, wenn Personen zu sehen sein können oder über sie gesprochen "
            "wird.",
        ),
    ),
}
FIX_CODES: Final = frozenset(_FIX)


def _build() -> MappingProxyType[str, MappingProxyType[str, str]]:
    table: dict[str, MappingProxyType[str, str]] = {}
    for code, (en, de) in _POLICY.items():
        table[code.message_key] = MappingProxyType({"en": en, "de": de})
    for check, (en, de) in _CHECK.items():
        table[check.message_key] = MappingProxyType({"en": en, "de": de})
    for key, (en, de) in (*_CONFIG.items(), *_REVIEW.items(), *_BUILDER_CLIENTS.items()):
        table[key] = MappingProxyType({"en": en, "de": de})
    for field, (en, de) in _PRESET_FLOORS.items():
        table[f"preset.floor.{field}"] = MappingProxyType({"en": en, "de": de})
    for field, (en, de) in _PRESET_HELP.items():
        table[f"preset.help.{field}"] = MappingProxyType({"en": en, "de": de})
    table["preset.invalid"] = MappingProxyType({"en": _PRESET_INVALID[0], "de": _PRESET_INVALID[1]})
    for check, ((title_en, title_de), (explain_en, explain_de)) in _FIX.items():
        table[f"fix.{check.value}.title"] = MappingProxyType({"en": title_en, "de": title_de})
        table[f"fix.{check.value}.explain"] = MappingProxyType({"en": explain_en, "de": explain_de})
    return MappingProxyType(table)


#: ``message_key -> {locale -> text}``.
MESSAGES: Final = _build()

_FALLBACK = {
    "en": "The request could not be completed.",
    "de": "Die Anfrage konnte nicht ausgeführt werden.",
}


def _locale(locale: str | None) -> str:
    if not locale:
        return DEFAULT_LOCALE
    primary = locale.replace("_", "-").split("-", 1)[0].lower()
    return primary if primary in SUPPORTED_LOCALES else DEFAULT_LOCALE


def message(key: str, locale: str | None = DEFAULT_LOCALE) -> str:
    """Plain-language text for ``key`` in ``locale`` (``de-DE`` -> ``de``).

    Unknown keys yield a generic text instead of the key itself, so that no
    internal identifier reaches the user.
    """
    lang = _locale(locale)
    entry = MESSAGES.get(key)
    if entry is None:
        return _FALLBACK[lang]
    return entry[lang]


def message_keys() -> frozenset[str]:
    """All known message keys."""
    return frozenset(MESSAGES)
