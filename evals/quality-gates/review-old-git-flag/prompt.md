---
max_turns: 12
allowed_tools: [Read, Glob, Grep, Skill]
disallowed_tools: [AskUserQuestion, Agent]
---

請用 quality-gates:code-review-claude skill review 下面這個 diff。review 在這個 session 進行即可，不要問我要在哪裡跑；只回報發現，不要修改。

背景：這個工具要支援 Ubuntu 20.04 內建的 git 2.25。

```diff
--- a/tool/project.py
+++ b/tool/project.py
@@ -1,6 +1,13 @@
 import subprocess
 from pathlib import Path


 def project_name() -> str:
-    return Path.cwd().name
+    """Name of the main repository, also inside a git worktree."""
+    result = subprocess.run(
+        ['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'],
+        capture_output=True, text=True,
+    )
+    if result.returncode != 0:
+        return Path.cwd().name
+    return Path(result.stdout.strip()).parent.name
```
