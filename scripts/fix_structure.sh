#!/bin/bash
# ==============================================================================
# fix_structure.sh — Reorganise the logserver project for clean, logical structure
#
# Actions:
#   1. Delete dead code (run_test_debug.py)
#   2. Remove committed build artifacts (clients/python/build, *.egg-info)
#   3. Move internal planning docs → docs/internal/
#   4. Rename test files from phase-based to descriptive names
#   5. Update all references in other files (README, startup.sh)
#   6. Fix .gitignore (deduplicate .env, add build artifact ignores)
#   7. Fix typo in scripts/seed_logs.py
#
# Usage:
#   bash scripts/fix_structure.sh
# ==============================================================================
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT=$(pwd)

echo "================================================"
echo "  Logserver Project Structure Cleanup"
echo "================================================"
echo ""
echo "Working directory: $ROOT"
echo ""

# ── 1. Delete dead code ──────────────────────────────────────────────────────

echo "1/7  Deleting dead code..."
if [ -f run_test_debug.py ]; then
    git rm -f run_test_debug.py
    echo "     ✓ Deleted run_test_debug.py"
else
    echo "     · run_test_debug.py already removed, skipping."
fi

# ── 2. Remove committed build artifacts ──────────────────────────────────────

echo "2/7  Removing committed build artifacts..."
ARTIFACTS_REMOVED=0

if [ -d clients/python/build ]; then
    git rm -rf clients/python/build
    echo "     ✓ Removed clients/python/build/"
    ARTIFACTS_REMOVED=1
fi

if [ -d clients/python/logserver_client.egg-info ]; then
    git rm -rf clients/python/logserver_client.egg-info
    echo "     ✓ Removed clients/python/logserver_client.egg-info/"
    ARTIFACTS_REMOVED=1
fi

if [ $ARTIFACTS_REMOVED -eq 0 ]; then
    echo "     · No build artifacts found, skipping."
fi

# ── 3. Move internal planning docs ───────────────────────────────────────────

echo "3/7  Moving internal planning docs to docs/internal/..."
mkdir -p docs/internal

for DOC in idea.md critique.md development_plan.md; do
    if [ -f "docs/$DOC" ]; then
        git mv "docs/$DOC" "docs/internal/$DOC"
        echo "     ✓ docs/$DOC → docs/internal/$DOC"
    else
        echo "     · docs/$DOC not found, skipping."
    fi
done

# ── 4. Rename test files ─────────────────────────────────────────────────────

echo "4/7  Renaming test files to descriptive names..."

declare -A TEST_RENAMES=(
    ["test_phase1.py"]="test_structure.py"
    ["test_phase2.py"]="test_database.py"
    ["test_phase3.py"]="test_api.py"
    ["test_phase4.py"]="test_clients.py"
    ["test_phase5.py"]="test_deployment.py"
)

for OLD_NAME in "${!TEST_RENAMES[@]}"; do
    NEW_NAME="${TEST_RENAMES[$OLD_NAME]}"
    if [ -f "tests/$OLD_NAME" ]; then
        git mv "tests/$OLD_NAME" "tests/$NEW_NAME"
        echo "     ✓ tests/$OLD_NAME → tests/$NEW_NAME"
    else
        echo "     · tests/$OLD_NAME not found, skipping."
    fi
done

# ── 5. Update references in other files ──────────────────────────────────────

echo "5/7  Updating file references..."

# README: docs/development_plan.md → docs/internal/development_plan.md
if [ -f README.md ]; then
    sed -i 's|docs/development_plan\.md|docs/internal/development_plan.md|g' README.md
    echo "     ✓ README.md — updated development_plan.md link"
fi

# startup.sh: test file references
if [ -f scripts/startup.sh ]; then
    sed -i 's|tests/test_phase1\.py|tests/test_structure.py|g' scripts/startup.sh
    sed -i 's|tests/test_phase2\.py|tests/test_database.py|g' scripts/startup.sh
    sed -i 's|tests/test_phase3\.py|tests/test_api.py|g' scripts/startup.sh
    sed -i 's|tests/test_phase4\.py|tests/test_clients.py|g' scripts/startup.sh
    sed -i 's|tests/test_phase5\.py|tests/test_deployment.py|g' scripts/startup.sh
    echo "     ✓ scripts/startup.sh — updated test file references"
fi

# ── 6. Fix .gitignore ────────────────────────────────────────────────────────

echo "6/7  Fixing .gitignore..."

cat > .gitignore << 'GITIGNORE'
# Python
__pycache__/
*.py[cod]
*$py.class
venv/
env/
.venv/
*.egg-info/
build/
dist/

# Javascript
node_modules/
package-lock.json
npm-debug.log*

# Docker
.dockerignore

# OS
.DS_Store
Thumbs.db

# Environment
.env
.pytest_cache/
GITIGNORE
echo "     ✓ .gitignore — deduplicated .env, added *.egg-info/ and build/ ignores"

# ── 7. Fix typo in seed_logs.py ──────────────────────────────────────────────

echo "7/7  Fixing typo in scripts/seed_logs.py..."
if [ -f scripts/seed_logs.py ]; then
    sed -i 's/Procesing/Processing/g' scripts/seed_logs.py
    echo "     ✓ Fixed 'Procesing' → 'Processing'"
fi

# ── Summary ──────────────────────────────────────────────────────────────────

echo ""
echo "================================================"
echo "  ✅ All structural fixes applied!"
echo "================================================"
echo ""
echo "New structure:"
echo "  docs/"
echo "    ├── agent_instructions.md      (user-facing)"
echo "    ├── javascript_client.md       (user-facing)"
echo "    ├── python_client.md           (user-facing)"
echo "    └── internal/"
echo "        ├── idea.md                (planning)"
echo "        ├── critique.md            (planning)"
echo "        └── development_plan.md    (planning)"
echo ""
echo "  tests/"
echo "    ├── test_structure.py          (was test_phase1.py)"
echo "    ├── test_database.py           (was test_phase2.py)"
echo "    ├── test_api.py                (was test_phase3.py)"
echo "    ├── test_clients.py            (was test_phase4.py)"
echo "    ├── test_deployment.py         (was test_phase5.py)"
echo "    └── test_e2e.py                (unchanged)"
echo ""
echo "Review the changes with:  git status && git diff --cached"
echo "Commit with:              git commit -m 'refactor: clean up project structure'"
