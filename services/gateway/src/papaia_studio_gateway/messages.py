"""Plain-language messages for gateway-only error codes (English and German).

Policy denials use :mod:`papaia_studio_core.messages`. The texts here cover what
only the gateway can report: an ended session, a failed CSRF check, an
exhausted budget, an unreachable upstream. The same rules apply as in the core
catalog: plain language with a next step, and no placeholders, so no resource
name can ever reach a user who may not know it exists.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Final

from papaia_studio_core import messages as core_messages
from papaia_studio_gateway.errors import ErrorCode

__all__ = ["GATEWAY_MESSAGES", "message"]

_TEXTS: dict[ErrorCode, tuple[str, str]] = {
    ErrorCode.KILLED: (
        "This app has been switched off by the administrators for now.",
        "Diese App wurde von der Verwaltung vorübergehend abgeschaltet.",
    ),
    ErrorCode.QUOTA_EXCEEDED: (
        "The usage budget for this function is used up for now. Please try again later or ask "
        "the app owner.",
        "Das Nutzungsbudget für diese Funktion ist vorerst aufgebraucht. Bitte versuchen Sie es "
        "später erneut oder wenden Sie sich an die verantwortliche Person der App.",
    ),
    ErrorCode.INVALID_PARAMS: (
        "The app sent a request the platform cannot process. Please report the problem.",
        "Die App hat eine Anfrage gesendet, die die Plattform nicht verarbeiten kann. Bitte "
        "melden Sie das Problem.",
    ),
    ErrorCode.NOT_FOUND: (
        "The requested item does not exist or is not available to you.",
        "Das angeforderte Element existiert nicht oder ist für Sie nicht verfügbar.",
    ),
    ErrorCode.CONFLICT: (
        "The data was changed at the same time by someone else. Please reload and try again.",
        "Die Daten wurden gleichzeitig von jemand anderem geändert. Bitte laden Sie neu und "
        "versuchen Sie es erneut.",
    ),
    ErrorCode.SESSION_EXPIRED: (
        "Your session has ended. Please sign in again.",
        "Ihre Sitzung ist abgelaufen. Bitte melden Sie sich erneut an.",
    ),
    ErrorCode.METHOD_NOT_ALLOWED: (
        "This function is not available on this platform.",
        "Diese Funktion ist auf dieser Plattform nicht verfügbar.",
    ),
    ErrorCode.PAYLOAD_TOO_LARGE: (
        "The request is too large. Please reduce the amount of data.",
        "Die Anfrage ist zu groß. Bitte verringern Sie die Datenmenge.",
    ),
    ErrorCode.CSRF_FAILED: (
        "The request could not be verified. Please reload the page.",
        "Die Anfrage konnte nicht überprüft werden. Bitte laden Sie die Seite neu.",
    ),
    ErrorCode.CONFIRMATION_REQUIRED: (
        "Nothing was changed: this change needs your confirmation first.",
        "Es wurde nichts geändert: Diese Änderung braucht zuerst Ihre Bestätigung.",
    ),
    ErrorCode.UNAVAILABLE: (
        "A connected service is not reachable right now. Please try again in a moment.",
        "Ein verbundener Dienst ist gerade nicht erreichbar. Bitte versuchen Sie es gleich "
        "noch einmal.",
    ),
    ErrorCode.INTERNAL: (
        "Something went wrong on the platform. Please try again or report the problem.",
        "Auf der Plattform ist ein Fehler aufgetreten. Bitte versuchen Sie es erneut oder melden "
        "Sie das Problem.",
    ),
    ErrorCode.RATE_LIMITED: (
        "Too many requests in a short time. Please wait a moment and try again.",
        "Zu viele Anfragen in kurzer Zeit. Bitte warten Sie einen Moment und versuchen Sie es "
        "erneut.",
    ),
    ErrorCode.DOWNSTREAM_DENIED: (
        "The source system refused this request for your account.",
        "Das Quellsystem hat diese Anfrage für Ihr Konto abgelehnt.",
    ),
    ErrorCode.FORBIDDEN_OR_NOT_FOUND: (
        "This is not available to you in this app.",
        "Das ist für Sie in dieser App nicht verfügbar.",
    ),
    ErrorCode.SCHEMA_DRIFT: (
        "A connected system has changed. The function is paused until the change has been checked.",
        "Ein verbundenes System hat sich geändert. Die Funktion ist pausiert, bis die Änderung "
        "geprüft ist.",
    ),
}

#: Information-flow, frame, volume and channel reasons (ADR-0020, ADR-0021).
#: They explain *what kind* of rule stopped the data, never which data.
_REASON_TEXTS: dict[str, tuple[str, str]] = {
    "ifc_label_above_clearance": (
        "This data is more sensitive than your access allows, so it cannot be shown to you here.",
        "Diese Daten sind schutzbedürftiger, als Ihre Berechtigung erlaubt. Sie können hier "
        "nicht angezeigt werden.",
    ),
    "ifc_reader_groups_missing": (
        "This data comes from a source that is limited to certain teams, so it cannot be shown "
        "to you here.",
        "Diese Daten stammen aus einer Quelle, die bestimmten Teams vorbehalten ist. Sie können "
        "hier nicht angezeigt werden.",
    ),
    "ifc_llm_label": (
        "The app has loaded data that this model may not process. Use a model that is "
        "enabled for this data or ask the app owner.",
        "Die App hat Daten geladen, die dieses Modell nicht verarbeiten darf. Nutzen Sie ein "
        "Modell, das für diese Daten freigeschaltet ist, oder wenden Sie sich an die "
        "verantwortliche Person der App.",
    ),
    "ifc_export_label": (
        "The data in this app may not be exported in this form.",
        "Die Daten in dieser App dürfen in dieser Form nicht exportiert werden.",
    ),
    "ifc_egress_label": (
        "The data in this app may not be sent to this destination.",
        "Die Daten in dieser App dürfen nicht an dieses Ziel gesendet werden.",
    ),
    "ifc_egress_restricted": (
        "The app holds data limited to certain teams; it may not be sent outside the platform.",
        "Die App enthält Daten, die bestimmten Teams vorbehalten sind. Sie dürfen die "
        "Plattform nicht verlassen.",
    ),
    "ifc_egress_target": (
        "This destination is not enabled by the administrators.",
        "Dieses Ziel ist von der Verwaltung nicht freigeschaltet.",
    ),
    "ifc_frame_unknown": (
        "This app window is no longer valid. Please reload the app.",
        "Dieses App-Fenster ist nicht mehr gültig. Bitte laden Sie die App neu.",
    ),
    "ifc_frame_foreign_session": (
        "This app window belongs to another sign-in. Please reload the app.",
        "Dieses App-Fenster gehört zu einer anderen Anmeldung. Bitte laden Sie die App neu.",
    ),
    "ifc_frame_foreign_release": (
        "This app window belongs to another app. Please reload the app.",
        "Dieses App-Fenster gehört zu einer anderen App. Bitte laden Sie die App neu.",
    ),
    "ifc_tool_argument_label": (
        "This app has seen data that may not be sent to this data source. Open the app again "
        "in a new window to start without that data.",
        "Diese App hat Daten gesehen, die nicht an diese Datenquelle gesendet werden dürfen. "
        "Öffnen Sie die App in einem neuen Fenster, um ohne diese Daten zu beginnen.",
    ),
    "ifc_store_write_down": (
        "These entries can be seen by people who may not see data this app has read, so it "
        "may not change or delete them.",
        "Diese Einträge sehen auch Personen, die Daten aus dieser App nicht sehen dürfen. Die "
        "App darf sie deshalb nicht ändern oder löschen.",
    ),
    "ifc_store_above_clearance": (
        "Your clearance is not enough for this data, so the entry was not saved: you could not "
        "see it afterwards. The administrators can give you a higher clearance.",
        "Ihre Freigabe reicht für diese Daten nicht. Der Eintrag wurde nicht gespeichert, weil "
        "Sie ihn danach selbst nicht sehen dürften. Die Verwaltung kann Ihre Freigabe erhöhen.",
    ),
    "ifc_frame_required": (
        "This app must be opened from the platform. Please reload the app.",
        "Diese App muss über die Plattform geöffnet werden. Bitte laden Sie die App neu.",
    ),
    "model_output_effect": (
        "This step would change data with an answer of a model. It runs only after "
        "you have confirmed it, and this app cannot ask for that confirmation yet. Nothing was "
        "changed.",
        "Dieser Schritt würde Daten mit einer Antwort eines Modells ändern. Er läuft erst, "
        "wenn Sie ihn bestätigt haben, und diese App kann die Bestätigung noch nicht einholen. "
        "Es wurde nichts geändert.",
    ),
    "entry_changed": (
        "The entry is saved, but it is no longer what you entered. Hand it over once more: you "
        "will then see what is sent.",
        "Der Eintrag ist gespeichert, entspricht aber nicht mehr Ihrer Eingabe. Übergeben Sie ihn "
        "noch einmal: Dann sehen Sie, was gesendet wird.",
    ),
    # Dashboard figures from papaia Data (S-16; codes STUDIO-DATA-001 to -005).
    "data_metric_unbound": (
        "This app does not show this figure from Data. Ask the person responsible for the app.",
        "Diese App zeigt diese Kennzahl aus Data nicht. Wenden Sie sich an die verantwortliche "
        "Person der App.",
    ),
    "data_unavailable": (
        "Data cannot be reached right now. No values are shown. Try again.",
        "Data ist gerade nicht erreichbar. Es werden keine Werte angezeigt. Erneut versuchen.",
    ),
    "data_withdrawn": (
        "This version of the figure was withdrawn. No values are shown. Ask the person "
        "responsible for the figure for a new version.",
        "Diese Version der Kennzahl wurde zurückgezogen. Es werden keine Werte angezeigt. Fragen "
        "Sie die verantwortliche Person nach einer neuen Version.",
    ),
    "data_refused": (
        "Data has no values of this figure that you may see. Ask the person responsible for it.",
        "Für diese Kennzahl liefert Data keine Werte, die Sie sehen dürfen. Wenden Sie sich an "
        "die verantwortliche Person.",
    ),
    "data_export_refused": (
        "These data may not be exported. Nothing was done. Use the view in the app.",
        "Diese Daten dürfen nicht exportiert werden. Es wurde nichts ausgeführt. Nutzen Sie die "
        "Ansicht in der App.",
    ),
    "data_selection": (
        "Data does not accept this selection for the figure. No values are shown. Change the "
        "filters or ask the person responsible for the app.",
        "Data nimmt diese Auswahl für die Kennzahl nicht an. Es werden keine Werte angezeigt. "
        "Ändern Sie die Filter, oder wenden Sie sich an die verantwortliche Person der App.",
    ),
    "write_not_enabled": (
        "The administration has not enabled this function for apps. Nothing was changed.",
        "Die Verwaltung hat diese Funktion nicht für Apps freigeschaltet. Es wurde nichts "
        "geändert.",
    ),
    "confirmation_invalid": (
        "The confirmation is no longer valid. Nothing was changed; please try again.",
        "Die Bestätigung ist nicht mehr gültig. Es wurde nichts geändert; bitte versuchen Sie "
        "es erneut.",
    ),
    "write_no_right": (
        "You do not have the right for this in the connected source. Nothing was changed.",
        "Dafür fehlt Ihnen das Recht in der Anbindung. Es wurde nichts geändert.",
    ),
    "store_no_grant": (
        "You do not have the right for this in this app. Ask the person responsible for the "
        "app if you need it.",
        "Dafür haben Sie in dieser App kein Recht. Wenden Sie sich an die verantwortliche "
        "Person der App, wenn Sie es brauchen.",
    ),
    "volume_budget": (
        "The daily amount of data for this app is used up. Please try again tomorrow or ask "
        "the app owner.",
        "Die tägliche Datenmenge für diese App ist aufgebraucht. Bitte versuchen Sie es morgen "
        "erneut oder wenden Sie sich an die verantwortliche Person der App.",
    ),
    "platform_update": (
        "The platform is being updated. You can go on reading; saving will be possible again "
        "shortly.",
        "Die Plattform wird gerade aktualisiert. Lesen geht weiter; Speichern ist in Kürze "
        "wieder möglich.",
    ),
    "platform_halt": (
        "The platform is stopped by an emergency halt. Nothing can be saved, sent or deleted "
        "and no model is asked; you can still read your data. The administrators will lift the "
        "halt.",
        "Die Plattform ist durch einen Not-Halt angehalten. Speichern, Senden, Löschen und "
        "Modellanfragen sind gesperrt; Ihre Daten können Sie weiter lesen. Die Verwaltung "
        "hebt den Halt auf.",
    ),
    "volume_frozen": (
        "This app was paused because it read unusually much data. The administrators have been "
        "informed.",
        "Diese App wurde angehalten, weil sie ungewöhnlich viele Daten gelesen hat. Die "
        "Verwaltung ist informiert.",
    ),
    "doc_class_unreadable": (
        "The source returned documents whose protection class could not be determined, so "
        "they cannot be shown.",
        "Die Quelle hat Dokumente geliefert, deren Schutzklasse nicht bestimmt werden konnte. "
        "Sie können deshalb nicht angezeigt werden.",
    ),
    "view_query_rejected": (
        "This data view is configured in a way the platform does not run. The administrators "
        "have to check it.",
        "Diese Datensicht ist so eingerichtet, dass die Plattform sie nicht ausführt. Die "
        "Verwaltung muss sie prüfen.",
    ),
    "egress_mail_disabled": (
        "Sending mail is not switched on for this platform.",
        "Der Mailversand ist auf dieser Plattform nicht eingeschaltet.",
    ),
    "egress_recipient_not_allowed": (
        "The recipients of this mail target may not receive data of this kind. The "
        "administrators have to check the target.",
        "Die Empfänger dieses Mailziels dürfen Daten dieser Art nicht erhalten. Die "
        "Verwaltung muss das Ziel prüfen.",
    ),
    "attachment_invalid": (
        "The photo could not be accepted. Use a JPEG photo of at most 10 MB.",
        "Das Foto konnte nicht angenommen werden. Verwenden Sie ein JPEG-Foto mit höchstens 10 MB.",
    ),
    "file_type_refused": (
        "This kind of file is not accepted. Use a PDF, a picture (PNG, JPEG, WebP), a text or "
        "CSV file, or a Word, Excel or PowerPoint document.",
        "Diese Art von Datei wird nicht angenommen. Verwenden Sie ein PDF, ein Bild (PNG, JPEG, "
        "WebP), eine Text- oder CSV-Datei oder ein Word-, Excel- oder PowerPoint-Dokument.",
    ),
    "file_unsafe": (
        "The file contains parts that can run code (macros, scripts, embedded programs), is "
        "encrypted or is damaged. Save it without them, for example as PDF, and try again.",
        "Die Datei enthält Teile, die Code ausführen können (Makros, Skripte, eingebettete "
        "Programme), ist verschlüsselt oder beschädigt. Speichern Sie sie ohne diese Teile, zum "
        "Beispiel als PDF, und versuchen Sie es noch einmal.",
    ),
    "file_too_large": (
        "The file is larger than this platform accepts. Please make it smaller or split it.",
        "Die Datei ist größer, als diese Plattform annimmt. Bitte verkleinern oder teilen Sie sie.",
    ),
    "file_infected": (
        "The virus scanner found harmful content in the file. It was not stored. Please tell "
        "your IT department.",
        "Der Virenscanner hat in der Datei schädlichen Inhalt gefunden. Sie wurde nicht "
        "gespeichert. Bitte informieren Sie Ihre IT.",
    ),
    "file_scanner_required": (
        "Files are only accepted with a virus scanner on this platform, and none is set up. "
        "Please ask the administrators.",
        "Dateien werden auf dieser Plattform nur mit Virenscanner angenommen, und es ist keiner "
        "eingerichtet. Bitte wenden Sie sich an die Verwaltung.",
    ),
    "file_scanner_unavailable": (
        "The virus scanner cannot be reached right now, so the file was not stored. Please try "
        "again later.",
        "Der Virenscanner ist gerade nicht erreichbar, deshalb wurde die Datei nicht "
        "gespeichert. Bitte versuchen Sie es später noch einmal.",
    ),
    "storage_quota_exceeded": (
        "This app has reached the storage its administrators allow. Nothing was saved; ask "
        "the person responsible for the app to delete old entries or to have the limit raised.",
        "Diese App hat den Speicherplatz erreicht, den die Verwaltung erlaubt. Es wurde nichts "
        "gespeichert; bitten Sie die verantwortliche Person der App, alte Einträge zu löschen "
        "oder die Grenze erhöhen zu lassen.",
    ),
    "file_not_ready": (
        "The file has not been checked yet. Please try again in a moment.",
        "Die Datei ist noch nicht geprüft. Bitte versuchen Sie es gleich noch einmal.",
    ),
    "speech_not_set_up": (
        "Speech recognition is not set up on this platform. Please type instead.",
        "Die Spracherkennung ist auf dieser Plattform nicht eingerichtet. Bitte tippen Sie "
        "stattdessen.",
    ),
    "speech_invalid": (
        "The recording could not be read. Please record again or type instead.",
        "Die Aufnahme konnte nicht gelesen werden. Bitte nehmen Sie noch einmal auf oder tippen "
        "Sie stattdessen.",
    ),
    "speech_too_long": (
        "The recording is too long. Please speak for at most 60 seconds.",
        "Die Aufnahme ist zu lang. Bitte sprechen Sie höchstens 60 Sekunden.",
    ),
    "speech_failed": (
        "The recording could not be turned into text. Please try again or type instead.",
        "Die Aufnahme konnte nicht in Text umgewandelt werden. Bitte versuchen Sie es noch einmal "
        "oder tippen Sie stattdessen.",
    ),
    "document_no_image_model": (
        "The model of this app cannot read images, so documents cannot be read. The "
        "administrators have to set up a model that reads images and mark it in the model "
        "catalog. You can fill in the fields yourself until then.",
        "Das Modell dieser App kann keine Bilder lesen, deshalb lassen sich keine Dokumente "
        "auslesen. Die Verwaltung muss ein Modell einrichten, das Bilder liest, und es im "
        "Modellkatalog kennzeichnen. Bis dahin können Sie die Felder selbst ausfüllen.",
    ),
    "document_failed": (
        "The document could not be read this time. Please try again or fill in the fields "
        "yourself.",
        "Das Dokument konnte diesmal nicht gelesen werden. Bitte versuchen Sie es noch einmal "
        "oder füllen Sie die Felder selbst aus.",
    ),
    "document_too_long": (
        "The document holds more text than can be read at once, so nothing was taken over. Use "
        "fewer pages or fill in the fields yourself.",
        "Das Dokument enthält mehr Text, als auf einmal gelesen werden kann. Es wurde nichts "
        "übernommen. Verwenden Sie weniger Seiten oder füllen Sie die Felder selbst aus.",
    ),
    "document_too_large": (
        "The pages are too large together. Use fewer pages.",
        "Die Seiten sind zusammen zu groß. Verwenden Sie weniger Seiten.",
    ),
    "attachment_unknown": (
        "The attachment does not exist or belongs to another app.",
        "Der Anhang existiert nicht oder gehört zu einer anderen App.",
    ),
    "assignee_unknown": (
        "This person cannot take the entry: they cannot open the app or may not edit its entries.",
        "Diese Person kann den Eintrag nicht übernehmen: Sie kann die App nicht öffnen "
        "oder darf darin keine Einträge bearbeiten.",
    ),
    "assignment_limit": (
        "This entry has been assigned so often that it cannot be assigned again. Enter it anew "
        "and assign the new entry. The history of this one is kept.",
        "Dieser Eintrag wurde so oft zugewiesen, dass er sich nicht noch einmal zuweisen lässt. "
        "Legen Sie ihn neu an und weisen Sie den neuen Eintrag zu. Der Verlauf dieses Eintrags "
        "bleibt erhalten.",
    ),
    "offline_entry_expired": (
        "This entry was saved offline more than 72 hours ago and was discarded.",
        "Dieser Eintrag wurde vor mehr als 72 Stunden offline gespeichert und verworfen.",
    ),
    "flow_input_invalid": (
        "The entries do not fit the workflow. Check the fields and send again; nothing was "
        "submitted.",
        "Die Eingaben passen nicht zum Ablauf. Prüfen Sie die Felder und senden Sie erneut; "
        "es wurde nichts übernommen.",
    ),
    "flow_delegation_required": (
        "This workflow acts in your name and needs your delegation first. Grant it in Flow, "
        "then send again; nothing was started.",
        "Dieser Ablauf handelt in Ihrem Namen und braucht zuerst Ihre Vollmacht. Erteilen Sie "
        "sie in Flow und senden Sie dann erneut; es wurde nichts gestartet.",
    ),
    "flow_not_startable": (
        "This workflow cannot be started at the moment. Ask the person responsible for the "
        "app; nothing was started.",
        "Dieser Ablauf lässt sich derzeit nicht starten. Wenden Sie sich an die verantwortliche "
        "Person der App; es wurde nichts gestartet.",
    ),
    "flow_quota": (
        "This workflow has reached its limit of runs for now. Nothing was started; please try "
        "again later.",
        "Dieser Ablauf hat die zulässige Zahl an Läufen vorerst erreicht. Es wurde nichts "
        "gestartet; bitte versuchen Sie es später erneut.",
    ),
    "flow_sign_in_again": (
        "Flow did not accept your sign-in. Please sign out and in again; if it stays that way, "
        "ask the administrators.",
        "Flow hat Ihre Anmeldung nicht angenommen. Bitte melden Sie sich ab und wieder an; "
        "bleibt es dabei, wenden Sie sich an die Verwaltung.",
    ),
    "flow_not_connected": (
        "Flow is not available to Studio at the moment. Nothing was sent; please try again "
        "later or ask the administrators.",
        "Flow steht Studio derzeit nicht zur Verfügung. Es wurde nichts gesendet; bitte "
        "versuchen Sie es später erneut oder wenden Sie sich an die Verwaltung.",
    ),
    "flow_target_missing": (
        "The administration has not enabled this process for apps yet. Nothing was started; the "
        "entry can be handed over later.",
        "Die Verwaltung hat diesen Ablauf noch nicht für Apps freigeschaltet. Es wurde nichts "
        "gestartet; der Eintrag lässt sich später übergeben.",
    ),
    "flow_process_enabled": (
        "This workflow is already enabled for apps.",
        "Dieser Ablauf ist bereits für Apps freigeschaltet.",
    ),
    "flow_request_invalid": (
        "Flow did not accept the request. Please give it a title of one line and keep the "
        "description shorter.",
        "Flow hat die Anfrage nicht angenommen. Bitte geben Sie einen einzeiligen Titel an und "
        "kürzen Sie die Beschreibung.",
    ),
    "flow_request_limit": (
        "You already have many open requests for workflows. Wait until some of them are "
        "decided, then ask again.",
        "Sie haben bereits viele offene Anfragen nach Abläufen. Warten Sie, bis einige "
        "entschieden sind, und fragen Sie dann erneut.",
    ),
    "flow_requests_unsupported": (
        "This Flow does not take requests for workflows yet. Copy the text and pass it on to "
        "the people who set up workflows.",
        "Dieses Flow nimmt noch keine Anfragen nach Abläufen an. Kopieren Sie den Text und "
        "geben Sie ihn an die Verwaltung von papaia Flow weiter.",
    ),
    "flow_enable_request_unknown": (
        "This request is no longer open.",
        "Diese Anfrage ist nicht mehr offen.",
    ),
    "flow_run_not_found": (
        "This run does not exist or was not started by you.",
        "Diesen Lauf gibt es nicht, oder Sie haben ihn nicht gestartet.",
    ),
    "flow_task_not_assigned": (
        "This task is not assigned to you. Ask the person it is assigned to or your deputy.",
        "Diese Aufgabe ist Ihnen nicht zugewiesen. Wenden Sie sich an die zuständige Person "
        "oder an Ihre Vertretung.",
    ),
    "flow_task_done": (
        "This task is already done. There is nothing more to do.",
        "Diese Aufgabe ist bereits erledigt. Es ist nichts weiter zu tun.",
    ),
    "flow_task_self_approval": (
        "You started this run yourself, so someone else has to decide. Nothing was sent.",
        "Sie haben diesen Lauf selbst gestartet. Deshalb muss eine andere Person entscheiden. "
        "Es wurde nichts gesendet.",
    ),
    "flow_task_changed": (
        "This task has changed since you opened it. Open it again and check it; nothing was sent.",
        "Diese Aufgabe hat sich geändert, seit Sie sie geöffnet haben. Öffnen Sie sie erneut "
        "und prüfen Sie sie; es wurde nichts gesendet.",
    ),
    "flow_task_voted": (
        "Your decision is already counted. Others still have to decide.",
        "Ihre Entscheidung ist bereits gezählt. Weitere Personen müssen noch entscheiden.",
    ),
    "flow_task_foreign": (
        "This app can only work on the task it was opened for.",
        "Diese App kann nur die Aufgabe bearbeiten, für die sie geöffnet wurde.",
    ),
    "flow_task_unbound": (
        "This app was not opened for a task. Open it from your task list.",
        "Diese App wurde nicht für eine Aufgabe geöffnet. Öffnen Sie sie aus Ihren Aufgaben.",
    ),
    "flow_task_invalid": (
        "The workflow did not accept the entries. Check them and send again.",
        "Der Ablauf hat die Eingaben nicht angenommen. Prüfen Sie sie und senden Sie erneut.",
    ),
    "flow_task_app_mismatch": (
        "This task belongs to another app. Open it from your task list.",
        "Diese Aufgabe gehört zu einer anderen App. Öffnen Sie sie aus Ihren Aufgaben.",
    ),
    "flow_task_release_too_old": (
        "The workflow needs a newer version of this app. The app owner has to activate it.",
        "Der Ablauf braucht eine neuere Version dieser App. Die verantwortliche Person der App "
        "muss sie aktivieren.",
    ),
    "builder_unavailable": (
        "No model is set up. The administration of the platform can set one up; "
        "until then, build with building blocks and templates.",
        "Kein Modell eingerichtet. Die Verwaltung der Plattform kann eines einrichten; "
        "bis dahin bauen Sie mit Bausteinen und Vorlagen.",
    ),
    "builder_backend_error": (
        "Model not available. Try again later, or build on with building blocks and templates.",
        "Modell nicht verfügbar. Versuchen Sie es später noch einmal, oder bauen Sie "
        "mit Bausteinen und Vorlagen weiter.",
    ),
    "builder_truncated": (
        "The build helper's answer was cut off before it was complete, so nothing was changed. "
        "Ask for a smaller step, for example one screen or one file at a time.",
        "Die Antwort der Bauhilfe brach ab, bevor sie vollständig war; es wurde nichts "
        "geändert. Bitten Sie um einen kleineren Schritt, zum Beispiel eine Seite oder eine "
        "Datei nach der anderen.",
    ),
    "builder_invalid_output": (
        "That did not work. The build helper could not produce a valid app this time, and "
        "nothing was saved. Describe the app again, perhaps in simpler steps, or build it "
        "with the building blocks yourself.",
        "Das hat nicht geklappt. Die Bauhilfe konnte diesmal keine gültige App erzeugen; es "
        "wurde nichts gespeichert. Beschreiben Sie die App noch einmal, gern in einfacheren "
        "Schritten, oder bauen Sie sie selbst aus Bausteinen.",
    ),
}

GATEWAY_MESSAGES: Final = MappingProxyType(
    {
        **{
            f"gateway.{code.value}": MappingProxyType({"en": en, "de": de})
            for code, (en, de) in _TEXTS.items()
        },
        **{
            f"gateway.{reason}": MappingProxyType({"en": en, "de": de})
            for reason, (en, de) in _REASON_TEXTS.items()
        },
    }
)


def message(key: str, locale: str | None = "en") -> str:
    """Text for a gateway or core message key (falls back to a generic text)."""
    entry = GATEWAY_MESSAGES.get(key)
    if entry is None:
        return core_messages.message(key, locale)
    primary = (locale or "en").replace("_", "-").split("-", 1)[0].lower()
    return entry.get(primary, entry["en"])
