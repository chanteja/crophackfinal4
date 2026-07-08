# CropDoctor V16 — Change Log

## Summary
8 critical production bugs fixed. Zero new features. All changes are backward-compatible.
No database migrations required.

---

## Files Changed

| File | Change |
|------|--------|
| `backend/app/core/database.py` | **ADD** `get_redis()` function — was referenced everywhere but never defined |
| `backend/app/core/config.py` | **ADD** `DASHBOARD_WS_TOKEN` setting |
| `engines/callbot/callbot_engine.py` | **ADD** `exotel_say()` + `exotel_say_gather()`; fix `handle_process` TTS; fix `SessionState._get_redis()` |
| `backend/app/api/v1/endpoints/dashboard_ws.py` | **REWRITE** WebSocket handler — fix N×N event delivery; add WS auth |
| `backend/app/workers/tasks.py` | Fix Celery broker URL; fix `process_image_async` bytes serialization |
| `backend/app/api/v1/endpoints/ivr.py` | Fix image task dispatch — base64-encode bytes for Celery |
| `backend/app/services/advisory_service.py` | **ADD** `DISTRICT_CENTROIDS` + `get_gps()` — IVR districts now resolve to real GPS |
| `infra/docker-compose.yml` | Fix `celery_worker` REDIS_URL to use Docker service name |

---

## Critical Fixes

### Fix 1: `get_redis()` Missing from `database.py` (STARTUP CRASH)
- **Root cause**: `main.py`, `events.py`, `dashboard_ws.py` all call `await get_redis()` but the function was never defined in `database.py` (only `init_redis()` and `close_redis()` existed). Every startup pre-warm, event publish, and WebSocket connection raised `ImportError` / `AttributeError`.
- **Fix**: Added `async def get_redis() -> Optional[Redis]` returning the module-level `redis_client`.
- **Impact**: Startup pre-warm, event bus, dashboard WS: 100% crash → functional.

### Fix 2: Dynamic TTS Text in `<Play>` → Silent IVR Results (CRITICAL UX)
- **Root cause**: V15 fixed static prompts via `tts_cache.py`. But `handle_process()` computed water/weather/diagnosis results as text strings and passed them to `exotel_gather()` which put them in `<Play>`. Exotel `<Play>` requires an HTTPS MP3 URL — passing raw text produces silent calls.
- **Fix**: Added `exotel_say()` and `exotel_say_gather()` using Exotel's native `<Say>` element. `handle_process()` now: (1) tries `get_tts_url()` for a CDN MP3 URL; (2) if CDN unavailable, falls back to `exotel_say_gather()` so results are spoken.
- **Impact**: All IVR result delivery: silent → audible. Affects water advisory, crop diagnosis, weather results.

### Fix 3: WebSocket N×N Event Delivery (DASHBOARD DUPLICATION)
- **Root cause**: Each WS connection spawned its own Redis `xread` loop AND called `manager.broadcast()` — which sends to all connected clients. With N clients on a worker, each event triggered N broadcasts to N clients = N² deliveries per event.
- **Fix**: Each connection's loop calls `await websocket.send_text(data)` directly (only to itself). `ConnectionManager` is retained only for `/api/v1/dashboard/stats` connection counting.
- **Impact**: Dashboard event flood eliminated. N clients now receive exactly 1 copy of each event.

### Fix 4: Celery Broker `localhost` in Docker (WORKERS DEAD)
- **Root cause**: V15 changed broker default from `sqs://` to `redis://localhost:6379/2`. Correct for bare metal; wrong in Docker where Redis is at `redis://redis:6379`. Celery workers could not connect → SMS delivery and image processing dead.
- **Fix**: `tasks.py` now derives `_redis_base` from `REDIS_URL` env var (same URL `database.py` uses). `docker-compose.yml` sets `REDIS_URL=redis://:password@redis:6379/0` for the `celery_worker` service.
- **Impact**: SMS delivery, image processing workers: unreachable → functional in Docker.

### Fix 5: `process_image_async` Bytes Not JSON-Serializable (IMAGE TASKS CRASH)
- **Root cause**: Celery uses JSON serialization by default. `process_image_async(image_bytes: bytes, ...)` passed raw bytes as the first argument. Python `bytes` raises `TypeError: Object of type bytes is not JSON serializable` on every image task dispatch.
- **Fix**: Task signature changed to `image_b64: str`. Caller (`ivr.py`) now encodes: `base64.b64encode(image_bytes).decode()`. Task decodes on entry.
- **Impact**: Crop image diagnosis task: crash on dispatch → functional.

### Fix 6: Duplicate Redis Connection Pool in `SessionState` (RESOURCE LEAK)
- **Root cause**: `SessionState._get_redis()` created its own `redis.asyncio.from_url()` pool (max_connections=10, socket_connect_timeout=1s) independent of `database.py`'s `redis_client`. Each gunicorn worker had two Redis pools: 4 workers × 2 pools × 10 connections = 80 Redis connections at startup (vs the intended 20).
- **Fix**: `SessionState._get_redis()` now delegates to `from backend.app.core.database import get_redis` — single shared pool.
- **Impact**: Redis connection count: 80 → 20 (−75%). Eliminates pool contention under load.

### Fix 7: IVR Districts Always Resolved to `INDIA_CENTROID` (WRONG WEATHER DATA)
- **Root cause**: `callbot_engine._compute_result()` called `STATE_CENTROIDS.get(district, INDIA_CENTROID)`. But IVR `DISTRICT_MAP` returns district names (`Guntur`, `Krishna`, `Warangal`, `Karimnagar`, `Other`) — and `STATE_CENTROIDS` only has state names. Every IVR water advisory and weather call used the India centroid (20.59°N, 78.96°E) instead of the farmer's actual location.
- **Fix**: Added `DISTRICT_CENTROIDS` dict (30 agricultural districts) and `get_gps(location)` function that checks district-level first, then state-level. `callbot_engine` now calls `get_gps(district)`.
- **Impact**: Water advisory accuracy: wrong GPS → correct district GPS. Weather data now geographically correct for IVR callers.

### Fix 8: WebSocket Missing Auth (SECURITY)
- **Root cause**: `/ws/events` streamed all call session data (phone numbers, locations, symptoms) to any unauthenticated client. In production, any script could connect and harvest farmer PII.
- **Fix**: `DASHBOARD_WS_TOKEN` env var (added to `config.py`). WS upgrade rejects with code 4401 if token doesn't match. Empty token = no auth (dev mode remains ergonomic).
- **Impact**: Dashboard event stream: unauthenticated public → token-protected in production.

---

## Setup / Migration

No code changes required beyond environment variables:

```bash
# Optional: set WS auth token (recommended for production)
echo "DASHBOARD_WS_TOKEN=$(openssl rand -hex 16)" >> backend/.env

# Docker: ensure REDIS_URL is set per-service (already in docker-compose.yml V16)
cd infra && docker-compose up -d
```

Dashboard WebSocket connection (updated for auth):
```javascript
const token = "your_dashboard_token";  // or "" for dev
const ws = new WebSocket(`wss://api.cropdoctor.app/ws/events?token=${token}`);
```
