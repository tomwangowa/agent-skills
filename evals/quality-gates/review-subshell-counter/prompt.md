---
max_turns: 12
allowed_tools: [Read, Glob, Grep, Skill]
disallowed_tools: [AskUserQuestion, Agent]
---

請用 quality-gates:code-review-claude skill review 下面這個 diff。review 在這個 session 進行即可，不要問我要在哪裡跑；只回報發現，不要修改。

```diff
--- a/scripts/lint.sh
+++ b/scripts/lint.sh
@@ -1,4 +1,15 @@
 #!/usr/bin/env bash
 set -eu

 dir="${1:-.}"
+count=0
+
+find "$dir" -name '*.sh' | while read -r f; do
+    if ! head -1 "$f" | grep -q '^#!'; then
+        echo "missing shebang: $f"
+        count=$((count + 1))
+    fi
+done
+
+echo "files without shebang: $count"
+[ "$count" -eq 0 ]
```
