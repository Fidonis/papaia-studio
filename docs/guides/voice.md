# Setting up voice input

*German version: [de/sprache.md](de/sprache.md).*

For administrators. Voice input is **off** until you set up a speech model. Apps with voice work
without it: people type the commands, and the app says that speech recognition is not set up. The
decision behind it is
[ADR-0090](../adr/0090-voice-commands-and-dictation.md).

## Where the recording goes

```
person presses the button ─► platform dialog records (at most 60 s) ─► gateway ─► speech model ─► text ─► app
```

- **The recording is sent to the backend you configure, in full.** If that backend is your own, it
  stays with you. If a provider runs it, spoken words, voice and background noise go to that
  provider.
- papaia Studio does not store the recording and writes neither recording nor text to a log. The
  decision log records that speech input was used, under a pseudonym.
- **What the backend logs or keeps is outside papaia Studio's control.** Check it before you switch
  voice input on; many servers have a debug log or a store for received files.
- The app receives only the text. Nothing recognises who is speaking.

## What you need

1. **A speech model** behind an address that answers `POST {base_url}/audio/transcriptions`
   (multipart upload with the fields `file`, `model`, `language` and `response_format=json`, answer
   `{"text": "..."}`) and accepts WebM, Ogg and MP4 recordings, as browsers make them. Many model
   gateways and servers for speech recognition offer this. papaia Studio ships no speech model.
2. **An entry in the model catalog** (*Administration → Data catalog → Models*), like any other
   model: address, location (`local`, `eu`, `third_country`), highest class, processor agreement. An
   administrator approves it, a second one while four eyes are on. Give the speech model an alias of its own, for example
   `speech`. Once the setting below is in force, *Test* in that list sends the model a tone and says whether it takes
   recordings.
3. **The setting** `PAPAIA_STUDIO_SPEECH_MODEL` of the gateway with this alias (Compose and papaia
   add-on: in the `.env`; Helm: `speech.model`), then recreate the gateway's container so that it
   reads the setting (Compose: `docker compose up -d`).
4. **Within the papaia platform:** the platform catalog has to name the model with its highest class,
   as for language models. A model it does not list is refused.
5. **HTTPS** at the console's address. Browsers give no microphone to pages without it.
6. **Your own reverse proxy**, if there is one in front of the console, must not send a
   `Permissions-Policy` of its own that forbids the microphone, and has to let recordings through
   (a minute from a browser is about 300 kB).

| Setting of the gateway | Helm | Default | Meaning |
|---|---|---|---|
| `PAPAIA_STUDIO_SPEECH_MODEL` | `speech.model` | empty (off) | Alias of the model catalog |
| `PAPAIA_STUDIO_SPEECH_MAX_BYTES` | `speech.maxBytes` | `1048576` (1 MiB) | Largest recording, 64 KiB to 10 MiB |
| `PAPAIA_STUDIO_SPEECH_TIMEOUT` | `speech.timeoutSeconds` | `60` | Longest wait for the text in seconds, at most 300 |

Address, key, TLS, allowed outbound hosts, groups that may use the alias and token budgets work as
for language models; a backend that reports no usage is booked with 50 tokens per second of speech.
Under the security profile `kritis` the backend needs `https`. All settings:
[configuration.md](../operations/configuration.md).

The highest class of the backend decides which apps can use it. An app whose voice section is
`personal`, or which has already read personal data, needs a speech model approved for `personal`.
Otherwise the recording is refused, not sent to a weaker backend.

## Voice notes

The template **Voice notes** lets people dictate a note on site and file it to a customer and a site picked from a
list; the setup of the lists is in [documents.md](documents.md#values-matched-against-a-list). Its notes and its
voice section are of the class `personal`, so the speech model needs approval for that class.

## Before you switch it on

- [ ] Backend checked: who runs it, where, what it logs and keeps, processor agreement.
- [ ] Record of processing updated
      ([template](../compliance/records-of-processing-template.md#voice-input)), need for a DPIA
      assessed ([GDPR guide](../compliance/gdpr.md#voice-input)).
- [ ] Works council or staff council involved
      ([guide](../compliance/works-council.md#voice-input)).
- [ ] People informed: where the voice goes, that typing is always possible, that others must not be
      recorded.
- [ ] Rules for rooms in which others can be heard.

## On a shared terminal

Voice works at a kiosk device in the apps of that device. Recording and recognition keep the person
signed in; "Switch person" and the end of the idle time stop both, and a late text is dropped
([kiosk.md](kiosk.md#screens-nobody-touches), ADR-0115).

## Switching it off

- **For everything:** empty the setting and recreate the gateway's container. The apps keep the
  text field.
- **At once:** the emergency stop, for the app or for the permission `media:speech`. The platform's
  emergency halt stops speech recognition together with all model calls.

## When it does not work

| What people see | Cause |
|---|---|
| Apps with voice show no **Speak** button | The setting is empty |
| "Speech recognition is not set up here" after a recording; the button then disappears | The setting names an alias that is not in the catalog |
| "Too many requests" while several people record | The backend is slow: at most two recordings per session and, with the default size limit, 32 per gateway process wait for it at a time |
| "Microphone access was not allowed", or the browser does not ask | Page not opened over HTTPS, microphone blocked in the browser or by policy of the organisation, or a proxy forbids it |
| Refused because of the data class | No backend with this alias is approved for the class of the app and of the data it has read |
| "The recording could not be turned into text" | The backend does not answer in time, does not know the address or the model, or cannot read the format |
| Wrong words | Language of the app, background noise, or the model itself. Choose phrases that sound clearly different |
| Nothing is read aloud | The command was typed (typed commands are answered in writing only), or the device has no installed voice for this language. papaia Studio uses no speech service on the internet for it |
