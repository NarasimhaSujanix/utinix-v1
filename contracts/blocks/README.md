# contracts/blocks

One JSON Schema (2020-12) per message block type: 29 in total, from the prototype (plan section 2.1).
Name files `<block-type>.schema.json`. The P0 set is: paragraph, list, source chips, notice, status line.
[ADR 0026](../../docs/adr/0026-structured-answers.md) (Proposed) would add heading, table, code,
callout and followups; `action` stays out of P0 until ActionRequest (#229) lands.
