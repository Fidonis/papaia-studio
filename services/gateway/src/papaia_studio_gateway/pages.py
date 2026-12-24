"""Server-rendered confirmation page for the device sign-in (RFC 8628, ADR-0021).

The page runs on the shell's origin, where the person is signed in. It is
deliberately small and has no scripts: a strict CSP (``default-src 'none'``,
a nonce for the one style block, ``form-action 'self'``,
``frame-ancestors 'none'``) means nothing on it can be injected, framed or
redirected elsewhere.

Wording follows the phishing-resistance guidance of RFC 8628 section 5.4:
the page names the requesting client and what it may do, shows the code for
comparison, says how long ago the request started, and tells the person to
deny whenever they did not start the sign-in themselves just now. The deny
button comes first in reading order and approve is never pre-focused.

Design: system font stack, light and dark mode via ``prefers-color-scheme``,
WCAG 2.2 AA contrast (body text >= 7:1, controls >= 4.5:1), visible focus
rings, 44 px touch targets, single column that works at 320 px width.
German or English from the person's locale.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

from papaia_studio_core.messages import message

__all__ = ["DevicePage", "render_device_page"]

_TEXT: dict[str, dict[str, str]] = {
    "en": {
        "title": "Confirm sign-in",
        "enter_title": "Sign in a device",
        "enter_intro": "Enter the code shown on your computer or in your builder tool.",
        "code_label": "Code",
        "continue": "Continue",
        "wants": "wants to act on your behalf",
        "channel_cli": "Command line (papaia-studio)",
        "channel_builder": "Builder assistant",
        "compare": "Check that this code matches exactly the one shown on your device:",
        "requested": "Requested {seconds} seconds ago. The code expires in {minutes} minutes.",
        "can": "If you allow it, this tool can",
        "can_1": "create apps and change drafts in your name,",
        "can_2": "read app files and catalog schemas up to the data class {ceiling}.",
        "never": "It can never publish, approve or roll back anything and never sees "
        "production data. Those steps always need you in this browser.",
        "warn_title": "Only continue if you started this yourself just now.",
        "warn": "If someone sent you this code or link, or you are not sure, choose "
        "“Deny”. Attackers use such codes to take over accounts.",
        "deny": "Deny",
        "approve": "Yes, it was me – allow",
        "signed_in_as": "Signed in as",
        "approved_title": "Sign-in confirmed",
        "approved": "You can return to your terminal or builder tool now.",
        "denied_title": "Sign-in denied",
        "denied": "Nothing was shared. You can close this page.",
        "refused_title": "This program cannot be connected",
        "invalid_title": "Code not valid",
        "invalid": "This code is unknown, already used or expired. Start the sign-in again "
        "on your device.",
        "busy": "Too many attempts. Please wait a minute and try again.",
    },
    "de": {
        "title": "Anmeldung bestätigen",
        "enter_title": "Gerät anmelden",
        "enter_intro": "Geben Sie den Code ein, der auf Ihrem Computer oder in Ihrem "
        "Bau-Werkzeug angezeigt wird.",
        "code_label": "Code",
        "continue": "Weiter",
        "wants": "möchte in Ihrem Namen handeln",
        "channel_cli": "Kommandozeile (papaia-studio)",
        "channel_builder": "Bau-Assistent",
        "compare": "Prüfen Sie, ob dieser Code genau dem auf Ihrem Gerät entspricht:",
        "requested": "Vor {seconds} Sekunden angefordert. Der Code läuft in {minutes} Minuten ab.",
        "can": "Wenn Sie zustimmen, kann dieses Werkzeug",
        "can_1": "in Ihrem Namen Apps anlegen und Entwürfe ändern,",
        "can_2": "App-Dateien und Katalog-Schemata bis zur Datenklasse {ceiling} lesen.",
        "never": "Es kann niemals veröffentlichen, freigeben oder zurückrollen und sieht "
        "keine Produktivdaten. Diese Schritte erfordern immer Sie in diesem Browser.",
        "warn_title": "Fahren Sie nur fort, wenn Sie dies gerade selbst gestartet haben.",
        "warn": "Wenn Ihnen jemand diesen Code oder Link geschickt hat oder Sie unsicher "
        "sind, wählen Sie „Ablehnen“. Angreifer nutzen solche Codes, um Konten zu "
        "übernehmen.",
        "deny": "Ablehnen",
        "approve": "Ja, das war ich – zulassen",
        "signed_in_as": "Angemeldet als",
        "approved_title": "Anmeldung bestätigt",
        "approved": "Sie können jetzt zu Ihrem Terminal oder Bau-Werkzeug zurückkehren.",
        "denied_title": "Anmeldung abgelehnt",
        "denied": "Es wurde nichts freigegeben. Sie können diese Seite schließen.",
        "refused_title": "Dieses Programm kann nicht verbunden werden",
        "invalid_title": "Code ungültig",
        "invalid": "Dieser Code ist unbekannt, bereits verwendet oder abgelaufen. Starten Sie "
        "die Anmeldung auf Ihrem Gerät neu.",
        "busy": "Zu viele Versuche. Bitte warten Sie eine Minute und versuchen Sie es erneut.",
    },
}

_STYLE = """
:root{color-scheme:light dark;--bg:#f6f7f9;--card:#fff;--fg:#14171c;--muted:#4a5260;
--line:#d5d9e0;--accent:#1d4ed8;--accent-fg:#fff;--warn-bg:#fff7e6;--warn-line:#b45309;
--warn-fg:#5c2d00;--ok:#166534;--bad:#991b1b;--focus:#1d4ed8}
@media (prefers-color-scheme:dark){:root{--bg:#0f1115;--card:#171a21;--fg:#eceff4;
--muted:#b4bccb;--line:#2c323d;--accent:#8fb4ff;--accent-fg:#0b1020;--warn-bg:#2a1f0d;
--warn-line:#f0b45a;--warn-fg:#ffe2b8;--ok:#86efac;--bad:#fca5a5;--focus:#8fb4ff}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 system-ui,-apple-system,
"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}
main{max-width:34rem;margin:0 auto;padding:2.5rem 1rem}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:1.5rem}
h1{font-size:1.4rem;line-height:1.3;margin:0 0 1rem}
.client{font-size:1.1rem;font-weight:600;margin:0}
.badge{display:inline-block;margin:.25rem 0 1rem;padding:.1rem .6rem;border:1px solid var(--line);
border-radius:999px;color:var(--muted);font-size:.85rem}
.code{font:600 1.8rem/1.2 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
letter-spacing:.15em;padding:.6rem .9rem;border:2px dashed var(--line);border-radius:8px;
display:inline-block;margin:.25rem 0 .5rem}
.muted{color:var(--muted);font-size:.92rem}
ul{padding-left:1.2rem}
.warn{background:var(--warn-bg);border-left:4px solid var(--warn-line);color:var(--warn-fg);
padding:.75rem 1rem;border-radius:6px;margin:1rem 0}
.warn strong{display:block}
.actions{display:flex;flex-wrap:wrap;gap:.75rem;margin-top:1.25rem}
button,input{font:inherit}
button{min-height:44px;padding:.55rem 1.1rem;border-radius:8px;border:1px solid var(--line);
background:transparent;color:var(--fg)}
button.primary{background:var(--accent);border-color:var(--accent);color:var(--accent-fg);
font-weight:600}
input{min-height:44px;width:100%;padding:.5rem .75rem;border:1px solid var(--muted);
border-radius:8px;background:var(--card);color:var(--fg);letter-spacing:.12em;
text-transform:uppercase}
label{display:block;font-weight:600;margin-bottom:.35rem}
:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
.ok{color:var(--ok)}.bad{color:var(--bad)}
footer{margin-top:1rem}
"""


@dataclass(frozen=True, slots=True)
class DevicePage:
    """What to render (``state``: enter, confirm, approved, denied, refused, invalid, busy)."""

    state: str
    locale: str
    csrf: str = ""
    user_code: str = ""
    client_name: str = ""
    channel: str = "cli"
    ceiling: str = "internal"
    age_seconds: int = 0
    expires_minutes: int = 0
    display_name: str = ""
    #: Reason of the state ``refused`` (:mod:`papaia_studio_core.messages`).
    message_key: str = ""


def _lang(locale: str) -> str:
    return "de" if locale.lower().startswith("de") else "en"


def render_device_page(page: DevicePage, nonce: str) -> str:
    """Complete HTML document; every dynamic value is escaped."""
    lang = _lang(page.locale)
    t = _TEXT[lang]
    e = escape
    csrf = f'<input type="hidden" name="csrf" value="{e(page.csrf)}">'
    if page.state == "confirm":
        channel = t["channel_builder"] if page.channel == "builder" else t["channel_cli"]
        body = f"""
<h1>{e(t["title"])}</h1>
<p class="client">{e(page.client_name)} <span class="muted">{e(t["wants"])}</span></p>
<span class="badge">{e(channel)}</span>
<p>{e(t["compare"])}</p>
<p class="code" aria-label="{e(t["code_label"])}">{e(page.user_code)}</p>
<p class="muted">{
            e(t["requested"].format(seconds=page.age_seconds, minutes=page.expires_minutes))
        }</p>
<p>{e(t["can"])}</p>
<ul><li>{e(t["can_1"])}</li><li>{e(t["can_2"].format(ceiling=page.ceiling))}</li></ul>
<p>{e(t["never"])}</p>
<div class="warn" role="note"><strong>{e(t["warn_title"])}</strong>{e(t["warn"])}</div>
<form method="post" action="/gw/v1/oauth/device">
{csrf}<input type="hidden" name="user_code" value="{e(page.user_code)}">
<div class="actions">
<button type="submit" name="decision" value="deny">{e(t["deny"])}</button>
<button type="submit" name="decision" value="approve" class="primary">{e(t["approve"])}</button>
</div></form>"""
    elif page.state in {"approved", "denied"}:
        cls = "ok" if page.state == "approved" else "bad"
        body = (
            f'<h1 class="{cls}">{e(t[page.state + "_title"])}</h1>'
            f'<p role="status">{e(t[page.state])}</p>'
        )
    elif page.state == "refused":
        body = (
            f'<h1 class="bad">{e(t["refused_title"])}</h1>'
            f'<p role="alert">{e(message(page.message_key, lang))}</p>'
        )
    else:
        notice = ""
        if page.state == "invalid":
            notice = (
                f'<p class="bad" role="alert"><strong>{e(t["invalid_title"])}.</strong> '
                f"{e(t['invalid'])}</p>"
            )
        elif page.state == "busy":
            notice = f'<p class="bad" role="alert">{e(t["busy"])}</p>'
        body = f"""
<h1>{e(t["enter_title"])}</h1>
{notice}
<p>{e(t["enter_intro"])}</p>
<form method="get" action="/gw/v1/oauth/device">
<label for="user_code">{e(t["code_label"])}</label>
<input id="user_code" name="user_code" autocomplete="one-time-code" inputmode="text"
 autocapitalize="characters" spellcheck="false" maxlength="9" required
 aria-describedby="code-hint">
<p id="code-hint" class="muted">XXXX-XXXX</p>
<div class="actions"><button type="submit" class="primary">{e(t["continue"])}</button></div>
</form>"""
    footer = ""
    if page.display_name:
        footer = f'<footer class="muted">{e(t["signed_in_as"])} {e(page.display_name)}</footer>'
    return f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="same-origin">
<title>{e(t["title"])} · papaia Studio</title>
<style nonce="{e(nonce)}">{_STYLE}</style></head>
<body><main><div class="card">{body}</div>{footer}</main></body></html>"""
