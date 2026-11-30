# Template: summary-assistant

Summarises a pasted text in short, medium or detailed form, streaming the
answer as it is generated.

| | |
|---|---|
| Permissions | `llm:default` (`with_data: false`) |
| System prompt | `prompts/summary.md` (declared in `spec.llm.system_prompts`, part of every review) |
| Risk tier as shipped | G for the scopes, T review for the system prompt |
| SDK calls | `user.me`, `llm.stream`, `ui.copy`, `ui.setTitle` |

## Model routing

The app names a logical model (`default`). The gateway picks the concrete
backend from the LLM catalog according to the data class in the request and
the preset (for example local models only for special categories). The app
never sees an endpoint or a key.

`with_data: false` means the app sends only what the user typed, never
connector or view data. The notice above the text field reminds users of this.

## The system prompt

`prompts/summary.md` is the reviewed text. The sandbox cannot read files at
runtime (`connect-src 'none'` applies to the app's own origin too), so
`prompt.js` carries a copy. The template test suite fails when the two
differ, so a change always shows up in `prompts/summary.md` and therefore in
the capability diff.

The pasted text is fenced with markers and labelled as material, not
instructions. This reduces, but does not remove, the effect of instructions
hidden in a pasted text; the answer is shown to the same user only and
cannot trigger any action.

## Streaming and accessibility

While streaming, the output carries `aria-busy="true"` so that screen readers
do not announce every fragment; the status line announces completion once.
"Stop" cancels the request through an `AbortSignal`.
