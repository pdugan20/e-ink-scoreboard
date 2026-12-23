#!/bin/bash

echo "Running all checks..."

ruff format --check . && \
ruff check . && \
npm run format:check && \
npm run lint

if [ $? -eq 0 ]; then
    echo "[SUCCESS] All checks passed!"
else
    echo "[ERROR] Some checks failed. Fix issues before committing."
    exit 1
fi
