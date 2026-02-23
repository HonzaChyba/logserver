#!/bin/bash
set -e

# Change directory to project root
cd "$(dirname "$0")/.."

echo "Setting up virtual environment..."
python3 -m venv venv
source venv/bin/activate

echo "Installing project and development dependencies..."
pip install -e ".[dev]"

echo "Checking Docker Compose status..."
if command -v docker-compose &> /dev/null; then
    docker-compose up -d postgres
elif command -v docker &> /dev/null && docker compose version &> /dev/null; then
    docker compose up -d postgres
else
    echo "Docker Compose not found. Please start the containers manually."
fi

echo "Running Phase 1, 2, and 3 sanity checks..."
pytest tests/test_structure.py tests/test_database.py tests/test_api.py

echo "Workspace setup and infrastructure blueprint is ready!"
