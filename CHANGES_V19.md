# CropDoctor V19 — Changes

## Changes from CTO Audit V19

### 1. Sarvam TTS (new file: `engines/voice/sarvam_tts.py`)
- Replaces Azure Neural TTS + gTTS fallback in `streaming_callbot.py`
- Uses Sarvam bulbul:v1; ~60% cheaper than Azure (₹0.80 vs ₹2.8/1k chars)
- Cost gate: phrases <30 chars use Exotel `<Say>` (free); Sarvam only for dynamic results
- Fallback: returns `b""` on error → caller uses Exotel `<Say>`

### 2. Retail AI market price (`engines/callbot/callbot_engine.py`)
- Added `_retail_ai_market_price()` — replaces static `MARKET_RESULT` dict
- Live mandi price via `RETAIL_AI_URL` env var; Redis cache 30 min
- Fallback to static `MARKET_RESULT` if `RETAIL_AI_URL` not set or request fails

### 3. Call summary fix (`backend/app/api/v1/endpoints/ivr.py`)
- Added `_save_call_summary()` — writes structured summary to Supabase `call_summaries`
- Dead-letter fallback: `/tmp/summary_{call_sid}.json` if DB write fails
- Redis pub/sub for live dashboard preserved
- `ivr_status()` now fires summary as `BackgroundTask` — Exotel webhook never blocked
- Alembic migration: `backend/alembic/versions/008_v19_call_summary.py`

### 4. Token cost reduction (`engines/callbot/streaming_callbot.py`)
- `_AGENT_SYSTEM` compressed from 312 → 63 tokens (removed farmer profile bloat)
- `CLAUDE_MODEL` switched from `claude-sonnet-4-6` → `claude-haiku-4-5` (5× cheaper)
- `max_tokens` guardrail: 300 → 120 (prevents unbilled 1k-token runaway responses)

### New env vars required
```
SARVAM_API_KEY=...        # already used for STT; now also for TTS
RETAIL_AI_URL=...         # Retail AI mandi price endpoint
RETAIL_AI_KEY=...         # Retail AI bearer token
```
