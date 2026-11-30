// SPDX-License-Identifier: MIT
// Copyright Fidonis GmbH and contributors
//
// The system prompt sent with every request. The reviewed source of truth is
// prompts/summary.md (declared under spec.llm.system_prompts, so every change
// shows up in the capability diff and needs review). The app cannot read that
// file at runtime (the sandbox has no network, not even to its own origin),
// hence this copy; the template test suite fails if the two differ.
// @ts-check

export const SYSTEM_PROMPT = `You summarise business texts for employees of the company.

Rules:
- Use only information contained in the text. Do not add facts, assumptions or advice.
- If the text is unclear or incomplete, say so instead of guessing.
- Keep names, numbers, dates and deadlines exactly as written.
- Do not evaluate, rank or judge people mentioned in the text.
- Write in the language requested by the user. Use plain language and short sentences.
- Structure: one sentence with the core message, then the key points as a bulleted list, then open questions or deadlines if there are any.
`;
