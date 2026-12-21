---
type: regex
pattern: '🔴[\s\S]*🟡[\s\S]*🟢[\s\S]*ADVERSARIAL[\s\S]*\n#{1,4} [^\n]*(Assumption|假設|前提)'
match: contains
---

The final message uses the full report format, in English or translated headings: 🔴 / 🟡 / 🟢 findings, ADVERSARIAL findings and assumptions, in that order.
