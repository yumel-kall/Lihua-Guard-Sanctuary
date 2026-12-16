#!/usr/bin/env bash
set -e
cd ~/lihua-rust

if [ -f .env ]; then
  set -a
  source .env
  set +a
fi

echo "🌸 Menyalakan Docker Web & Rust AI Engine..."
docker compose up -d
docker compose restart lihua-web

pkill -9 -f lihua_voice_bridge.py 2>/dev/null || true
pkill -9 -f rf_wifi_sensor.py 2>/dev/null || true

if [ -f tools/rf_wifi_sensor.py ]; then
  .venv/bin/python3 tools/rf_wifi_sensor.py >/tmp/lihua_sensor.log 2>&1 &
fi

exec .venv/bin/python3 tools/lihua_voice_bridge.py
