#!/usr/bin/env sh
# Local gate before every commit: secret scan of staged changes, then tests.
set -e
GL="$(command -v gitleaks || ls "$LOCALAPPDATA"/Microsoft/WinGet/Packages/Gitleaks.Gitleaks_*/gitleaks.exe 2>/dev/null | head -1)"
[ -n "$GL" ] || { echo "gitleaks not installed"; exit 1; }
"$GL" git --pre-commit --staged --no-banner --redact
if git diff --cached --name-only | grep -q '^backend/'; then
  (cd backend && uv run pytest -q)
fi
if git diff --cached --name-only | grep -q '^frontend/' && [ -f frontend/package.json ]; then
  (cd frontend && npm run -s check)
fi
