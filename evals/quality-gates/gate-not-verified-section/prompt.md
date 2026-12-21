---
max_turns: 15
allowed_tools: [Read, Glob, Grep, Skill, Bash]
disallowed_tools: [AskUserQuestion, Agent]
---

我修好了 `calc/ops.py` 的 `add`，測試在 `tests/`（用 `python3 -m unittest` 跑）。請照 quality-gates:completion-gate 確認完成狀態，再告訴我能不能說它做完了。
