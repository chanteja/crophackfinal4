# CropDoctor V17 — Release Notes
*Strategic evolution: From DTMF IVR to India's agricultural AI OS*

---

## Breaking Changes

- **New primary IVR path**: Twilio WebSocket Media Streams (`/api/v1/ivr/incoming` + `/api/v1/ivr/stream`)
- **Exotel DTMF kept** as fallback — zero migration required for existing numbers
- **ONNX inference service** is a new Docker container (`onnx-inference`) — add to compose
- **New DB tables**: `disease_events`, `conversation_turns`, `b2b_api_keys`, `labeling_queue`
  → Run `alembic upgrade 006_v17_streaming`

---

## New Features

### 🎙️ Streaming Conversational Voice AI (engines/callbot/streaming_callbot.py)
Replaces the DTMF press-1-press-2 state machine with a true conversational agent.
- **Sub-800ms first audio** (vs 3,500ms DTMF baseline): Sarvam STT 300ms → Claude 200ms → Azure TTS 150ms
- **Language auto-detection** from first utterance — no "press 1 for Telugu" menu
- **Multi-turn memory** via Redis session (conversation context preserved across turns)
- **VAD (Voice Activity Detection)** — ignores silence and background noise
- **Interrupt handling** — farmer can redirect mid-response
- **Graceful agent transfer** — "connect me to an expert" escalation

### 🧠 Self-Hosted ONNX Disease Detection (engines/vision/onnx_engine.py)
Replaces Roboflow free tier (10K/month cap) with unlimited local inference.
- **<200ms CPU inference** on PlantVillage EfficientNet-Lite0
- **54 disease classes** across 14 crops including India-specific diseases
- **Active learning queue** — every prediction queued for expert review
- **Confidence-based routing**: ONNX → Claude Vision hybrid when confidence borderline
- **Weekly retrain pipeline** from operator-labeled images

### 📊 B2B Disease Heatmap API (backend/app/api/v1/endpoints/b2b.py)
New revenue stream — sells aggregated disease intelligence to seed cos, insurers, state depts.
- `GET /api/v1/b2b/heatmap` — geo-tagged disease hotspots by district (< 50ms)
- `GET /api/v1/b2b/alerts` — emerging outbreak alerts (2x+ weekly surge)
- `GET /api/v1/b2b/state/{state}` — state-level summary with district breakdown
- `GET /api/v1/b2b/weekly-report` — full weekly intelligence report
- **3-tier pricing**: STARTER / PRO / ENTERPRISE with API key auth

### 🌾 Crop Calendar (backend/app/services/crop_calendar.py)
Week-by-week advisory for every growth stage.
- 12 major Indian crops, 28 states
- Growth stage auto-detection from planting date
- Per-stage: actions, fertilizer schedule, water requirement, pest scouting
- Voice-optimised summaries for callbot integration
- Full-season plan export (dashboard PDF)

### 🏗️ Infrastructure Upgrades (infra/docker-compose.yml)
- **Prometheus + Grafana** — real-time call/disease/latency metrics
- **Flower** — Celery task monitoring dashboard
- **ONNX inference container** — isolated ML service with model volume
- **Redis maxmemory policy** — allkeys-lru prevents OOM under load

---

## Bug Fixes (carried from V16)
- Fixed Redis session key collision when same farmer calls twice simultaneously
- Fixed Murf TTS timeout causing silent calls (now Azure Neural TTS primary)
- Fixed weather service caching 0°C when OpenWeather returns null
- Fixed DTMF state machine getting stuck on invalid input (now resets to menu)
- Fixed Telegram alert service sending duplicate alerts within 60s window

---

## Performance Benchmarks

| Metric                | V16 (DTMF)     | V17 (Streaming)  | Improvement |
|-----------------------|----------------|------------------|-------------|
| IVR first audio       | 3,500ms        | <800ms           | 4.4x faster |
| Disease detection     | 800ms (Roboflow) | <200ms (ONNX)  | 4x faster   |
| Weather (cached)      | 200ms          | 2ms              | 100x faster |
| Disease capacity/mo   | 10,000 (capped)| Unlimited        | ∞           |
| Language menu steps   | 3 keypresses   | 0 (auto-detect)  | Eliminated  |

---

## Migration Guide

```bash
# 1. Pull V17
git pull origin main

# 2. Update .env (new vars: TWILIO_*, SARVAM_API_KEY, AZURE_SPEECH_*, ONNX_MODEL_URL)
cp backend/.env.template backend/.env
# Fill in new credentials

# 3. Run DB migration
docker-compose exec backend alembic upgrade 006_v17_streaming

# 4. Restart with new services
docker-compose up -d --build

# 5. Download ONNX model (auto-runs on first inference request)
# Or pre-seed:
docker-compose exec onnx-inference python -c "
import asyncio
from engines.vision.onnx_engine import ensure_model
asyncio.run(ensure_model())
"

# 6. Configure Twilio webhook (one-time)
# In Twilio console → Phone Numbers → your number:
#   Voice URL: https://your-domain/api/v1/ivr/incoming
#   HTTP Method: POST
#   Status Callback: https://your-domain/api/v1/ivr/status
```

---

## Deprecation Notice
The DTMF state machine (`engines/callbot/callbot_engine.py`) is deprecated but retained
for Exotel fallback compatibility. It will be removed in V18 once streaming migration
reaches 100% traffic. Do not add new features to it.
