# ASSIST-P02: signed member list for group rooms (smallest common denominator)

| | |
|---|---|
| Target | `papaia-assist` |
| Status | draft, not filed; the Studio side is implemented (ADR-0072 decisions 15 and 20, S-20) |
| IDs | Studio ADR-0072 decisions 15 and 20, ASSIST-P01, ISB WS-14 |
| Dependencies | ASSIST-P01 (context `X-Papaia-Assist-Context`) |
| Patch | follows when the Assist maintainers agree on the claim |

## Problem

Until now a group room received public content only: Studio could not know who else reads the
answer. The product owner decided that a group room may see what **every** member may see
(smallest common denominator), for rooms of up to 100 members. Studio can evaluate this only if
Assist states, with the same signature as the rest of the context, who the members are.

## Proposal

1. For a group room, Assist sends with every call a second header next to the context,
   `X-Papaia-Room-Participants`: a compact JWS signed with the context key (ES256, header exactly
   `alg`, `kid`, `typ: papaia-room-participants+jwt`) with exactly the claims `iss`, `aud`, `qid`
   (the question), `room_id`, `participants` (the `sub` of every member, the caller included,
   distinct), `iat`, `exp` (at most 60 s later) and `jti` (new per call; Studio refuses a repeat
   within 120 s).
   - Above 100 members Assist sends no list; Studio then answers with public content, as before.
   - Members Assist cannot map to a subject of the realm (guests, external accounts) are listed
     with a stable placeholder that matches no account; Studio counts them as members without the
     right. Assist never leaves a member out to obtain a fuller answer.
   - Direct conversations never carry the header; Studio refuses it with `ty_room: direct`. The
     context itself no longer carries `ty_participants` (refused).
2. The list describes the room at the moment of the question. Assist signs a new one for every
   call and never reuses it.
3. Studio's answer in a group room has one shape: `room`, `abstracted`, `columns`, `rows`,
   `count`, `truncated`, `link`, `data_class`. Assist shows `abstracted` answers as a summary with
   the link and never tries to find out which member lacks the right (for example by repeating the
   question with smaller lists); such probing is limited by Studio's own rate limit for group
   answers and visible in its decision log.
4. Refusals Assist should map to a neutral message: `participants_*` (list malformed, more than
   100 subjects, caller missing, expired, repeated), `forbidden` (a member may not open the app),
   `unavailable` (Studio could not look up the members), `rate_limited`.

## Acceptance criteria (tests)

- A group room of three members, one of whom may not open the app: the app is not offered and a
  call is refused; Assist shows a neutral message, no rows.
- A group room of 101 members: no list; Studio offers only public queries.
- A list that lacks the caller, holds duplicates or more than 100 subjects, or is sent twice is
  refused by Studio (`participants_*`).
- A changed list without a new signature fails the signature check.
- No message of Assist names a member as the reason for an abstracted answer.

## Security impact

The list is personal data of the room's members; it travels only inside the short-lived signed
context to Studio, which uses it for one evaluation and logs only the member count and the
outcome. A wrong list can only make an answer smaller (unknown members count as without the
right), except when Assist leaves members out; therefore the list must come from the channel's
own member directory, never from user input.
