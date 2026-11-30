---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: ADR-0020, ADR-0030; workshop simulations (five of five criticised the ineffective tag classes)
informed: connector administrators, data protection officers
---

# Document classes come from connector result metadata, evaluated by the gateway

## Context and problem statement

Classes attach to tools. A Paperless search returning an HR document carried the tool's class.
The add-on's `collections` block (tag `hr` → `employee`) was never evaluated and pretended a
control. It is removed in release 0.2 (M4); this ADR decides how real per-document classes work.

## Decision drivers

- Labels must follow the most sensitive document in a result.
- Withheld documents must not become an oracle (ADR-0030).
- Unknown structure must fail closed.
- No change to the MCP servers is required, though they may add metadata.

## Considered options

1. A connector-level `document_classification` block: which tools, where the item list is, which
   attribute (tags), rules from attribute values to classes; evaluated by the gateway on
   structured results.
2. Ask MCP servers to return a class per item.
3. Keep tool-level classes only.

## Decision outcome

Chosen option 1. Each item's class is the maximum of the tool class and every matching rule. The
result label joins all items, including items removed because the reader's clearance is lower, so
removal leaks nothing. Unparseable results or items without the attribute get the highest rule
class, or the call is refused, per configuration. Rule changes, including lowering, need a second
person. Option 2 remains possible later as an additional input.

### Consequences

- Good, because the label follows the document without server changes.
- Bad, because rules depend on tag hygiene in the source; the documentation says so.
- Neutral, because results that carry no tags are treated as the most sensitive configured case.

### Confirmation

Gateway tests per rule, clearance filtering and unreadable modes; a loader test that refuses the
old `collections` key.

## More information

Contract §4 M4, §5 S4, §8 EXT-3.
