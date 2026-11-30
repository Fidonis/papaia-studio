# Template: shift-checklist

Shift handover for shared terminals and phones: area, shift, five checks and open points for the
next shift. Built for the kiosk and shift-terminal mode (contract §5 S9) and for offline inserts on
phones (contract §6 C2). See [docs/guides/kiosk.md](../../docs/guides/kiosk.md) and
[docs/guides/offline.md](../../docs/guides/offline.md).

| | |
|---|---|
| Permissions | `store:handovers` |
| Store | `handovers` (class `internal`, no personal columns) |
| Offline | `spec.offline.tables: [handovers]` (insert only) |
| Risk tier as shipped | G, private reach (T once shared with the shift teams) |
| SDK calls | `user.me`, `store.query/insert`, `ui.setTitle` |

## Why no names

The record describes machines and tasks, never people: who handed over is not stored, and the
hint under "Open points" asks people not to name colleagues. This keeps the app out of
performance monitoring (works-council category `allowed` in most framework agreements) and lets
it run at shared terminals without personal data on screen.

## Shared terminals (kiosk mode)

On a registered kiosk device the platform signs every person in afresh, ends the session after a
short idle time and blocks export, copy and links. The template adds its part: after each
handover the form is cleared completely and focus returns to the heading, so the next person
starts with an empty form. The template uses no export, copy or link functions, so it runs
unchanged in kiosk sessions.

## Offline on phones

With `spec.offline`, the shell keeps new handovers in an encrypted queue on the device when there
is no connection and sends them once the same person is signed in again (at most 72 hours). The
app then says "saved on this device" instead of "saved". Reading the last handovers needs a
connection. On kiosk devices offline queuing is refused by the platform.

## Adapting

- Change `AREAS` and `CHECKS` and their messages (both languages).
- Keep the table at class `internal` or lower; offline queuing is refused above the preset's
  `offline_max_class` (at most `internal`).
