#!/bin/bash
# ============================================================================
# Zamara Fee Audit Engine — Quick Start
# ============================================================================
set -e

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"

echo "╔══════════════════════════════════════════════════════╗"
echo "║      Zamara Fee Audit Engine — Starting...          ║"
echo "╚══════════════════════════════════════════════════════╝"

# Ensure data directory exists
mkdir -p data

# Check if database exists; if not, seed it
if [ ! -f "data/zamara_audit.db" ]; then
    echo ""
    echo "📦 No database found. Seeding test data..."
    python3 -m data.seed
    echo ""
    echo "✅ Database seeded successfully."
fi

echo ""
echo "🚀 Starting API server on http://localhost:8000"
echo "📖 API docs available at http://localhost:8000/docs"
echo ""

# Start the server
python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
