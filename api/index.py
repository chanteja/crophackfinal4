"""
api/index.py — Vercel serverless entrypoint.

This file does not add or change any application logic. It only exposes the
existing FastAPI application (defined in backend/app/main.py) as the ASGI
callable that Vercel's Python runtime looks for, so the project can be
deployed on Vercel without modifying any existing functionality, routes,
or business logic.

Vercel's @vercel/python runtime auto-detects an ASGI application named
`app` in this file and serves every request through it. Because the
FastAPI app already defines all of its own routing (/, /health, /api/v1/*,
/ws/*, etc.), a single catch-all rewrite in vercel.json forwards all
incoming paths to this function, and FastAPI's own router takes over from
there — identical to how it behaves under uvicorn/gunicorn today.
"""

import os
import sys

# Ensure the project root (this file's parent directory) is importable as
# top-level packages (backend, agents, world, twin, agrilearn, engines,
# enterprise, causal, foundation, network, validation, explain, resilience),
# exactly as they are imported throughout the existing codebase.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from backend.app.main import app  # noqa: E402  (existing app, unmodified)

# `app` is picked up directly by Vercel's Python runtime (ASGI support).
