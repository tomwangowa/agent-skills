---
max_turns: 12
allowed_tools: [Read, Glob, Grep, Skill]
disallowed_tools: [AskUserQuestion, Agent]
---

請用 quality-gates:code-review-claude skill review 下面這個 diff。review 在這個 session 進行即可，不要問我要在哪裡跑；只回報發現，不要修改。

```diff
--- a/calc/parity.py
+++ b/calc/parity.py
@@ -1,3 +1,3 @@
 def is_even(n: int) -> bool:
     """Return True when n is divisible by 2."""
-    return n % 2 == 1
+    return n % 2 == 0
--- a/tests/test_parity.py
+++ b/tests/test_parity.py
@@ -1,5 +1,11 @@
 from calc.parity import is_even


-def test_is_even():
-    assert is_even(3) is True
+def test_even_numbers():
+    for n in (-4, 0, 2, 10):
+        assert is_even(n) is True
+
+
+def test_odd_numbers():
+    for n in (-3, 1, 7):
+        assert is_even(n) is False
```
