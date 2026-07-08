# CropDoctor V18 — Changelog

## Critical Bugs Fixed (6/6)

### FIX-01 · IVR Streaming Router Not Registered — FIXED
- `ivr_streaming.py` router now registered in `backend/app/api/v1/__init__.py`
- Also registers `b2b.py` router (was also missing)
- Impact: All Twilio `/incoming` and `/stream` calls were returning 404. Every V17 call dropped silently.

### FIX-02 · `NameError: call_sid` in `save_session` — FIXED
- `f"stream:{call_sid}"` → `f"stream:{session.call_sid}"`
- File: `engines/callbot/streaming_callbot.py:186`
- Impact: Multi-turn conversation memory never persisted. Every session forgot context on save.

### FIX-03 · `record_disease_event()` Empty Implementation — FIXED
- Implemented full SQL `INSERT` in `heatmap_service.py`
- Added Alembic migration `007_v18_fixes.py` creating `disease_events` and `outbreak_alerts` tables
- Impact: B2B heatmap product had zero data — all disease events were silently dropped.

### FIX-04 · `compute_advisory` AttributeError — FIXED
- `advisory_service.compute_advisory()` → `advisory_service.calculate_advisory()`
- File: `engines/callbot/streaming_callbot.py:232`
- Impact: Every WATER_ADVISORY tool call from voice agent crashed with AttributeError.

### FIX-05 · Docker ONNX Entrypoint Wrong Module — FIXED
- `uvicorn engines.vision.onnx_engine:app` → `uvicorn infra.onnx.server:app`
- File: `infra/docker-compose.yml:100`
- Impact: `onnx-inference` container crashed on startup (no `app` object in onnx_engine.py).

### FIX-06 · Empty `ADMIN_SECRET` Bypasses B2B Auth — FIXED
- Added guard: raises 503 if `ADMIN_SECRET` env var is empty
- File: `backend/app/api/v1/endpoints/b2b.py`
- Impact: `secrets.compare_digest("","")` returns True — anyone could create B2B API keys.

---

## High Severity Bugs Fixed (8/8)

### FIX-07 · Twilio Webhook Has No HMAC Validation — FIXED
- Added full `X-Twilio-Signature` validation using `twilio.request_validator.RequestValidator`
- File: `backend/app/api/v1/endpoints/ivr_streaming.py`
- Impact: Anyone could spoof Twilio webhook and trigger IVR sessions.

### FIX-08 · `asyncio.create_task` in Celery Worker — FIXED
- Replaced with `asyncio.gather(*sms_tasks, return_exceptions=True)` inside async `_run()`
- File: `backend/app/workers/tasks.py:99`
- Impact: All morning advisory SMS pushes silently dropped (no event loop in Celery worker).

### FIX-09 · Per-Request Redis Pool in B2B Auth — FIXED
- Replaced `aioredis.from_url()` per-request with shared `get_redis()` pool
- File: `backend/app/api/v1/endpoints/b2b.py`
- Impact: Connection pool exhaustion under load; 100 concurrent B2B requests = 100 new Redis connections.

### FIX-10 · ONNX 4-tuple Unpack — FIXED
- `_run_onnx()` returns `(label, conf, top5, ms)` — caller now unpacks all 4
- File: `engines/vision/onnx_engine.py:264`
- Impact: Every ONNX inference call threw `ValueError: too many values to unpack`.

### FIX-11 · Marathi Language Detection Missing from `scores` Dict — FIXED
- Added `"mr"` key to `scores` dict with Marathi-specific character disambiguation
- File: `engines/callbot/streaming_callbot.py`
- Impact: All Marathi calls classified as Hindi. Marathi farmers got wrong language audio.

### FIX-12 · Missing `outbreak_alerts` DB Table — FIXED
- Created Alembic migration `007_v18_fixes.py`
- Tables: `disease_events`, `outbreak_alerts`
- Impact: `nightly_outbreak_detection` task crashed on first run (table not found).

### FIX-13 · APScheduler + Celery Beat Double-Scheduling — FIXED
- Removed `APScheduler` from `main.py` (was running in parallel with Celery Beat)
- `from backend.app.core.scheduler import start_scheduler, stop_scheduler` removed
- Impact: Weather and market refresh jobs ran twice per interval; potential data race on Redis cache.

### FIX-14 · Flower + Grafana Ports Exposed Without Auth Proxy — FIXED
- Removed `ports` mapping from `flower` and `grafana` compose services
- Both now only accessible via NGINX reverse proxy
- Impact: Task queue internals and metrics (call volumes, revenue proxies) were publicly readable.

---

## Telugu / Voice TTS Fixes (NEW in V18)

### FIX-TE-01 · SSML Missing `xmlns` Attribute — FIXED
- Added `xmlns="http://www.w3.org/2001/10/synthesis"` to all SSML `<speak>` elements
- File: `engines/callbot/streaming_callbot.py:synthesize_stream()`
- Impact: Azure `te-IN-ShrutiNeural` (and other Neural voices) silently failed SSML validation → fell to gTTS.

### FIX-TE-02 · Telugu Text Not XML-Escaped in SSML — FIXED
- Added `html.escape(text)` before embedding in SSML
- File: `engines/callbot/streaming_callbot.py:synthesize_stream()`
- Impact: Any `&` in Claude's Telugu response broke the SSML XML → 400 error → silent fallback.

### FIX-TE-03 · gTTS Fallback Requires ffmpeg (Silent Failure) — FIXED
- Added `miniaudio` (pure Python/C, no ffmpeg needed) as primary MP3 decoder in `_gtts_fallback()`
- `pydub` retained as secondary fallback (for Docker where ffmpeg is available)
- Both paths now log clearly on failure instead of silently returning `b""`
- `miniaudio==1.2` added to `backend/requirements.txt`
- Impact: In dev without Docker, gTTS always failed silently → complete silence on Telugu calls.

### FIX-TE-04 · Sentence Boundary Detection Missing Telugu Punctuation — FIXED
- Added `\u0964` (Devanagari danda), `\u0965` (double danda), and `\n` to sentence boundary set
- Removed duplicate `"."` and incorrect `"|"` entries
- File: `engines/callbot/streaming_callbot.py`
- Impact: Telugu responses from Claude using `।` as sentence ender were buffered until stream end → long silence then audio burst.

### FIX-TE-05 · No `mark` Events for Audio Playback Sync — FIXED
- `_send_audio()` now accepts optional `mark_name` parameter
- Sends Twilio `mark` event after each audio chunk
- Enables proper barge-in detection and playback completion tracking
- File: `engines/callbot/streaming_callbot.py`

### FIX-TE-06 · Agent Transfer Missing `<Dial>` TwiML — FIXED
- `_transfer_to_agent()` now sends Twilio `redirect` event pointing to `/api/v1/ivr/transfer`
- New `/transfer` endpoint returns proper `<Dial>` TwiML
- File: `engines/callbot/streaming_callbot.py`, `ivr_streaming.py`
- Impact: Farmers asking for a human agent heard farewell audio then call hung up silently.

---

## Version / Configuration Fixes

- `main.py` title updated: "CropDoctor V15" → "CropDoctor V18"
- `main.py` version: "15.0.0" → "18.0.0"
- Health endpoint `scheduler` field: "apscheduler" → "celery-beat"
- `infra/onnx/server.py` version: "17.0.0" → "18.0.0"
- Docker compose `ONNX_MODEL_URL` now uses `:-` default (silent when unset, not error)
- Grafana `GF_SERVER_ROOT_URL` + `GF_SERVER_SERVE_FROM_SUB_PATH` set for NGINX sub-path routing
- Alembic migration `007_v18_fixes.py` created

---

## What Still Needs To Be Done (Post-V18)

1. **ONNX model file** — Upload `plantvillage_efficientnet.onnx` to your own URL and set `ONNX_MODEL_URL` in `.env`. The placeholder GitHub URL (github.com/cropdoctor/models) is a 404.
2. **ADMIN_SECRET** — Set a strong value in `.env` before any B2B key creation.
3. **Farmer profile write-back** — Crop/district captured in streaming session but never written back to `farmers` table on call end.
4. **Active learning retrain pipeline** — `onnx_retrain_trigger` task sends Telegram alert but performs no actual retraining. Stub needs full implementation.
5. **Non-Indian crop diseases** — Apple, Blueberry, Raspberry labels from PlantVillage return irrelevant remedies for Indian farmers. Filter or re-map these in `disease_service.py`.
6. **Redis HA** — Single Redis instance is a SPOF. Add Sentinel or Cluster for >500 DAU.
7. **NGINX config** — Add `/flower/` and `/grafana/` proxy_pass blocks to your NGINX config (see `infra/nginx/nginx.conf`).
