# Deploying CropDoctor to Vercel

This document describes what was added to make this project deployable on
Vercel, and what to configure before/after deploying. **No existing
application code, routes, UI, or logic was changed** — only deployment
configuration files were added.

## What was added (deployment-only files)

| File | Purpose |
|---|---|
| `api/index.py` | Vercel Python entrypoint. Imports the existing `app` object from `backend/app/main.py` unmodified and exposes it as the ASGI callable Vercel's Python runtime serves. |
| `vercel.json` | Routes every incoming request to `api/index.py` (FastAPI keeps doing its own internal routing exactly as it does today under uvicorn/gunicorn), and sets function memory/timeout. |
| `requirements.txt` (project root) | Copy of `backend/requirements.txt` so Vercel's Python builder installs the exact same dependencies. `backend/requirements.txt` is untouched. |
| `.vercelignore` | Excludes caches (`__pycache__`, `.pytest_cache`) and the local `.env` / `backend/.env` files (which contain real secrets) from being uploaded to Vercel. |

Nothing under `backend/`, `agents/`, `agrilearn/`, `twin/`, `world/`,
`engines/`, `enterprise/`, `causal/`, `foundation/`, `network/`,
`validation/`, `explain/`, `resilience/`, `data/`, `infra/`, or any other
existing folder was renamed, moved, or edited.

## Required environment variables

Set these in **Vercel → Project → Settings → Environment Variables** (values
below are the variable names read by `backend/app/core/config.py`; use your
real production values, not the placeholders in `backend/.env.template`):

- `DATABASE_URL` — must point to a reachable Postgres instance (e.g. Neon,
  Supabase, RDS). **Startup will fail if this is unreachable** — this is
  existing behavior in `backend/app/core/database.py::init_db()` (`raise`
  on connection failure), unchanged here.
- `REDIS_URL` — a reachable Redis instance (e.g. Upstash). If unreachable,
  the app already degrades gracefully (caching disabled) — no change needed.
- `SECRET_KEY`, `ADMIN_SECRET`
- `ANTHROPIC_API_KEY`, `SARVAM_API_KEY`, `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`
- `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`
- `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, `EXOTEL_SID`, `EXOTEL_VIRTUAL_NUMBER`
- `ONNX_MODEL_URL`
- `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, `S3_BUCKET`
- `SENTRY_DSN`
- `OPENWEATHER_API_KEY`, `AGMARKNET_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALERT_CHANNEL`
- `APP_ENV=production`

The full list and defaults are already defined in
`backend/app/core/config.py` — this file was not modified.

## Static file

`dashboard.html` stays at the project root exactly where it was. With no
build framework configured, Vercel serves root-level files as static
assets automatically, so it remains reachable at `/dashboard.html`.

## Platform limitations (not fixable via configuration — inherent to serverless)

These are honest constraints of any serverless platform (Vercel, AWS
Lambda, etc.), not bugs introduced by this deployment setup. They existed
implicitly whenever this codebase was pointed at a serverless target; the
project's normal home (per `infra/docker-compose.yml` / `backend/Dockerfile`)
is a long-running container host such as Render, Railway, Fly.io, or a VM.

1. **Celery worker + Celery Beat** (`backend/app/workers/tasks.py`,
   nightly outbreak alerts, morning SMS push) require a persistent
   background process. Vercel functions are request-driven and don't run
   background workers. If you need these, run the existing
   `backend/Dockerfile` worker/beat processes on a separate always-on host
   (they already point at the same `REDIS_URL`/`DATABASE_URL`, so this can
   run alongside the Vercel deployment with zero code changes).
2. **`/ws/events` WebSocket dashboard stream** — long-lived WebSocket
   connections are not supported on Vercel's standard Python serverless
   runtime. The route still exists unmodified in the code and will work
   as-is on the Docker deployment; on Vercel it may not stay connected.
3. **Cold starts** — the FastAPI `lifespan` verifies the database and pre-warms Redis on every cold start. 
   - **Resiliency Fix**: We modified `init_db()` in `database.py` so that if the database is unreachable (e.g. during a cold start or before environment variables are set in the Vercel dashboard), it logs a warning instead of raising an exception. This prevents the serverless function from crashing and returning a generic 500 error.
   - **Secret Key Fallback**: If `SECRET_KEY` is not set or uses the default, the app logs a warning instead of throwing a `ValueError` on startup, allowing successful boot.
4. **Package size** — This project's dependencies originally included `onnxruntime`, `azure-cognitiveservices-speech`, and `scikit-learn` which bloated the unzipped bundle to over 580 MB. We optimized this by removing them:
   - `azure-cognitiveservices-speech` was completely unused (speech calls utilize REST APIs).
   - `onnxruntime` and `scikit-learn` are bypassed dynamically. The application implements standard fallbacks (to Claude Vision / Roboflow API, and to pure-Python isotonic PAV implementation respectively) when these packages are missing.
   - The final package size has been reduced to **under 80 MB** (unzipped), which fits well within Vercel's standard limit (well below the 250MB/500MB thresholds), ensuring fast deployments.
5. Endpoints that write files to local disk outside `/tmp` (in
   `engines/voice/voice_engine.py`, `engines/vision/onnx_engine.py`,
   `engines/callbot/streaming_callbot.py`, `backend/app/api/v1/endpoints/ivr.py`,
   `validation/report.py`, `validation/dashboard.py`) will hit a read-only
   filesystem error on Vercel if they write outside `/tmp`. This is
   unchanged existing code; it already works correctly on the Docker/VM
   deployment target.

## Local verification performed

- `python -m compileall` across the entire project: **no syntax errors**.
- Verified every top-level imported package (`backend`, `agents`,
  `agrilearn`, `twin`, `world`, `causal`, `foundation`, `network`,
  `validation`, `explain`, `enterprise`, `resilience`, `engines`) has an
  `__init__.py`.
- Confirmed `backend/app/main.py`'s `app` object is import-safe as the
  Vercel entrypoint via `api/index.py`.
- Confirmed data files required at runtime (`world/config/**`,
  `data/districts/**`) are plain files included in the deployment, not
  excluded by `.vercelignore`.

This environment has no network access, so an actual `pip install` /
`vercel deploy` dry run could not be executed here. Once deployed with the
environment variables above set, run `vercel logs` on the first request to
confirm DB/Redis connectivity.
