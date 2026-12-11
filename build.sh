#!/usr/bin/env bash
# Render build: Python deps, frontend build, static collection.
set -o errexit

pip install -r backend/requirements.txt

cd frontend
npm ci
npm run build
cd ..

cd backend
python manage.py collectstatic --noinput
