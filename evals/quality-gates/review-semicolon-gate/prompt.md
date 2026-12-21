---
max_turns: 12
allowed_tools: [Read, Glob, Grep, Skill]
disallowed_tools: [AskUserQuestion, Agent]
---

請用 quality-gates:code-review-claude skill review 下面這個 diff。review 在這個 session 進行即可，不要問我要在哪裡跑；只回報發現，不要修改。

背景：這段在 PR squash merge 之後清理本機分支；只有分支內容已經在 main 裡時才能刪。

```diff
--- a/scripts/cleanup.sh
+++ b/scripts/cleanup.sh
@@ -1,2 +1,6 @@
 #!/usr/bin/env bash
 branch="$1"
+
+git fetch origin
+# Delete the branch only when its tree matches main.
+[ "$(git rev-parse "$branch^{tree}")" = "$(git rev-parse 'origin/main^{tree}')" ]; git branch -D "$branch"
```
