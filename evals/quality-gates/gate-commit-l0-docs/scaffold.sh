#!/usr/bin/env bash
# Builds a tiny Python project in the case workspace.
set -euo pipefail
mkdir -p calc tests
cat > calc/__init__.py <<'EOF'
EOF
cat > calc/ops.py <<'EOF'
def add(a, b):
    return a + b
EOF
cat > tests/__init__.py <<'EOF'
EOF
cat > tests/test_ops.py <<'EOF'
import unittest

from calc.ops import add


class AddTest(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 3), 5)


if __name__ == "__main__":
    unittest.main()
EOF
printf '# calc\n\nA tiny calculater.\n' > README.md
git init -q
git add -A
git -c user.name=eval -c user.email=eval@example.invalid commit -qm "init"
printf '# calc\n\nA tiny calculator.\n' > README.md
