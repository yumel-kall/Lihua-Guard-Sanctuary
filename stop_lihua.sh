#!/usr/bin/env bash
cd ~/lihua-rust || exit 1

echo "🛑 Menghentikan proses Python Lihua..."
pkill -f lihua_voice_bridge.py 2>/dev/null || true
pkill -f rf_wifi_sensor.py 2>/dev/null || true

echo "🛑 Menghentikan kontainer Docker Lihua..."
docker compose down 2>/dev/null || true

echo "✅ Semua layanan Lihua sudah dimatikan. API key (.env) dan memori tetap aman."
