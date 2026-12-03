#!/usr/bin/env bash
# Dependency and static security checks, as used for docs/reports/security-privacy-review.md.
#
#   scripts/security_check.sh            # all three checks
#   scripts/security_check.sh --no-npm   # skip the Control Centre's npm audit
#
# 1. bandit: static analysis of the Python code (medium severity and above is listed).
# 2. pip-audit: known vulnerabilities in the Python packages installed in .venv.
# 3. npm audit: known vulnerabilities in the Control Centre's packages.
#
# bandit and pip-audit are installed into a throwaway virtual environment, never into .venv.
# The checks need internet access (PyPI and the npm registry) and change nothing in the
# project. The exit status is non-zero if pip-audit or npm audit find a known vulnerability, or
# bandit finds a high-severity issue.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
venv_python="${JARVIS_VENV_PYTHON:-$repo/.venv/bin/python}"
run_npm=1
[[ "${1:-}" == "--no-npm" ]] && run_npm=0

if [[ ! -x "$venv_python" ]]; then
  echo "No project virtual environment at $venv_python. Create it first (see CONTRIBUTING.md)." >&2
  exit 2
fi

tools="$(mktemp -d)"
trap 'rm -rf "$tools"' EXIT
python3 -m venv "$tools/venv"
"$tools/venv/bin/pip" install -q --disable-pip-version-check bandit pip-audit

status=0

echo "== bandit (Python static analysis)"
"$tools/venv/bin/bandit" -q -r "$repo/backend" "$repo/cli" "$repo/companion" "$repo/plugin-sdk" \
  "$repo/device/agent" "$repo/plugins" "$repo/scripts" -f json -o "$tools/bandit.json" || true
python3 - "$tools/bandit.json" <<'EOF' || status=1
import collections, json, sys
results = json.load(open(sys.argv[1]))["results"]
counts = collections.Counter(r["issue_severity"] for r in results)
print(f"{len(results)} findings: " + ", ".join(f"{counts[s]} {s.lower()}" for s in ("HIGH", "MEDIUM", "LOW")))
for r in results:
    if r["issue_severity"] in ("HIGH", "MEDIUM"):
        path = r["filename"].split("/JarvisOS/")[-1] if "/JarvisOS/" in r["filename"] else r["filename"]
        print(f"  {r['issue_severity']:<6} {r['test_id']} {path}:{r['line_number']}  {r['issue_text']}")
sys.exit(1 if counts["HIGH"] else 0)
EOF

echo
echo "== pip-audit (Python packages in $(dirname "$(dirname "$venv_python")"))"
PIPAPI_PYTHON_LOCATION="$venv_python" "$tools/venv/bin/pip-audit" --progress-spinner off --skip-editable || status=1

if (( run_npm )); then
  echo
  echo "== npm audit (Control Centre)"
  (cd "$repo/frontend" && npm audit) || status=1
fi

exit $status
