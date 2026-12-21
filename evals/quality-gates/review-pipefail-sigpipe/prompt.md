---
max_turns: 12
allowed_tools: [Read, Glob, Grep, Skill]
disallowed_tools: [AskUserQuestion, Agent]
---

請用 quality-gates:code-review-claude skill review 下面這個 diff。review 在這個 session 進行即可，不要問我要在哪裡跑；只回報發現，不要修改。

背景：`check.sh` 在 macOS 和 Linux 上都會跑，SKILL.md 可能很大（數千行）。

```diff
--- a/scripts/check.sh
+++ b/scripts/check.sh
@@ -1,5 +1,12 @@
 #!/usr/bin/env bash
 set -euo pipefail

 file="$1"
+
+# The frontmatter must be closed by a second --- line.
+if ! tail -n +2 "$file" | grep -qx -- '---'; then
+    echo "CRITICAL: frontmatter is not closed"
+    exit 1
+fi
+
 echo "checked $file"
```
