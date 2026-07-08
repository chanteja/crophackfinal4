# CropDoctor V20 — India's Agricultural Decision Intelligence Platform
## State Estimation · Bayesian Reasoning · Monte Carlo Digital Twin · Governed Decisions · Streaming Voice · B2B Data API

**New in V20:** `/api/v1/decision/irrigation` — every recommendation is now an
optimization result with uncertainty (P10/P90), evidence, factor attribution,
governance audit, and an outcome-tracking learning loop. See ARCHITECTURE.md,
CHANGELOG.md, IMPLEMENTATION_SUMMARY.md. 31/31 tests: `pytest tests/test_v20_intelligence.py`

> "A farmer in Warangal says 'mere dhan mein peela pad gaya hai' and gets
> a specialist-grade answer in <800ms on a ₹500 feature phone. No app. No internet." 

---

## V17 at a Glance

| | V16 (DTMF) | V17 (Streaming) |
|---|---|---|
| Voice IVR | press-1-2-3 | Conversational AI |
| First audio | 3,500ms | <800ms |
| Language detection | 3 keypresses | Auto from first word |
| Disease detection | Roboflow 10K/mo cap | ONNX self-hosted, unlimited |
| Detection latency | 800ms | <200ms |
| Revenue model | None | B2B API ₹50K–5L/mo |
| Monitoring | None | Prometheus + Grafana + Flower |

## Quick Start

```bash
cp backend/.env.template backend/.env   # fill in credentials
docker-compose -f infra/docker-compose.yml up -d --build
docker-compose exec backend alembic upgrade head
```

Configure Twilio webhook → `https://your-domain/api/v1/ivr/incoming`

## New in V17

- `engines/callbot/streaming_callbot.py` — Twilio WebSocket conversational agent
- `engines/vision/onnx_engine.py` — Self-hosted PlantVillage ONNX, 54 diseases
- `backend/app/api/v1/endpoints/b2b.py` — B2B heatmap API with 3 pricing tiers
- `backend/app/services/heatmap_service.py` — Disease aggregation + outbreak detection
- `backend/app/services/crop_calendar.py` — Week-by-week advisory for 12 crops
- `backend/app/workers/tasks.py` — Nightly outbreak alerts + morning SMS push
- `infra/onnx/` — Dedicated ONNX inference container
- `infra/prometheus/` — Metrics collection
- `dashboard.html` — Elite operator console (dark mode, live call feed, B2B panel)

## B2B API

```bash
# District heatmap (STARTER+)
GET /api/v1/b2b/heatmap?state=Andhra Pradesh&days=30
X-API-Key: cd_your_key

# Outbreak alerts (PRO+)
GET /api/v1/b2b/alerts

# Weekly report (PRO+)
GET /api/v1/b2b/weekly-report
```

| Tier | Price | Features |
|---|---|---|
| STARTER | ₹50K/mo | Heatmap, 30-day |
| PRO | ₹2L/mo | Alerts, state summaries, reports |
| ENTERPRISE | ₹5L/mo | Raw events, custom geofence |

See CHANGES_V17.md for full migration guide.
"# crophackfinal4" 
