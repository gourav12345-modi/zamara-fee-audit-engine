#!/bin/bash
# Production start script for Railway and other PaaS hosts.
set -euo pipefail

cd "$(dirname "$0")"
mkdir -p data

echo "Seeding database..."
python3 -m data.seed

PORT="${PORT:-8000}"
echo "Starting server on 0.0.0.0:${PORT}..."
exec python3 -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT}"
