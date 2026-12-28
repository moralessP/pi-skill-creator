#!/usr/bin/env bash
# Smoke test for pi-skill-creator: syntax check + skill validation.
# Usage:
#   tests/smoke_test.sh          # fast checks (no pi calls)
#   tests/smoke_test.sh --e2e    # also run a real trigger eval (needs pi + model)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SKILL_DIR="$REPO_ROOT/skills/pi-skill-creator"
SCRIPTS="$SKILL_DIR/scripts"

echo "== Syntax check (py_compile) =="
python3 -m py_compile "$SCRIPTS"/*.py
echo "OK"

echo "== Skill validation (quick_validate) =="
python3 "$SCRIPTS/quick_validate.py" "$SKILL_DIR"

if [[ "${1:-}" == "--e2e" ]]; then
    echo "== End-to-end trigger eval (requires pi) =="
    command -v pi >/dev/null || {
        echo "ERROR: pi not found on PATH"; exit 1
    }
    TMP_EVAL="$(mktemp)"
    # Remove the temp eval set on any exit (including failures under set -e).
    trap 'rm -f "$TMP_EVAL"' EXIT
    cat >"$TMP_EVAL" <<'EOF'
[
  {"query": "I want to build a small agent skill for my team, can you help me set it up?", "should_trigger": true},
  {"query": "What's the weather like in Paris today?", "should_trigger": false}
]
EOF
    (cd "$SCRIPTS/.." && python3 -m scripts.run_eval \
        --eval-set "$TMP_EVAL" \
        --skill-path "$SKILL_DIR" \
        --runs-per-query 1 --num-workers 2 --timeout 120)
    rm -f "$TMP_EVAL"
    echo "E2E OK"
fi

echo "== All checks passed =="
