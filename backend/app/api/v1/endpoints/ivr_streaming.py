"""
backend/app/api/v1/endpoints/ivr_v17.py — CropDoctor V17 Streaming IVR
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Adds Twilio Media Streams WebSocket endpoint alongside the legacy Exotel
DTMF handler. Traffic is gradually migrated via Twilio TwiML routing.

Old path:  POST /api/v1/ivr/exotel/*  (DTMF state machine — kept for compat)
New path:  POST /api/v1/ivr/incoming   (TwiML → WebSocket redirect)
           WS   /api/v1/ivr/stream     (Twilio Media Streams handler)

Migration plan:
  Week 1–2:  10% of new Twilio numbers → streaming
  Week 3–4:  50% → streaming
  Week 5+:   100% → streaming, Exotel kept for fallback only
"""

from __future__ import annotations

import logging
import os

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import PlainTextResponse

from engines.callbot.streaming_callbot import handle_media_stream

logger = logging.getLogger("cropdoctor.ivr_v17")
router = APIRouter(prefix="/api/v1/ivr", tags=["IVR"])

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN  = os.getenv("TWILIO_AUTH_TOKEN", "")
BASE_URL           = os.getenv("BASE_URL", "https://api.cropdoctor.in")

# ── TwiML: Incoming call → connect to WebSocket stream ───────────────────────

@router.post("/incoming", response_class=PlainTextResponse,
             summary="Twilio incoming call webhook — returns TwiML to start Media Stream")
async def incoming_call(request: Request):
    """
    Twilio calls this URL when a farmer calls the CropDoctor number.
    Validates X-Twilio-Signature HMAC before processing.
    Returns TwiML that tells Twilio to open a WebSocket Media Stream.
    """
    # ── Twilio signature validation ───────────────────────────────────────────
    if TWILIO_AUTH_TOKEN:
        from twilio.request_validator import RequestValidator
        validator = RequestValidator(TWILIO_AUTH_TOKEN)
        url = str(request.url)
        twilio_signature = request.headers.get("X-Twilio-Signature", "")
        body = await request.body()
        import urllib.parse
        try:
            form_params = dict(urllib.parse.parse_qsl(body.decode("utf-8")))
        except Exception:
            form_params = {}
        if not validator.validate(url, form_params, twilio_signature):
            logger.warning(f"Invalid Twilio signature for {url}")
            from fastapi.responses import Response
            return Response(status_code=403, content="Forbidden")
        form = form_params
    else:
        form_data = await request.form()
        form = dict(form_data)

    call_sid = form.get("CallSid", "unknown")
    from_number = form.get("From", "")

    logger.info(f"Incoming call: {call_sid} from {from_number}")

    # TwiML: Connect Media Streams to our WebSocket
    stream_url = f"wss://{BASE_URL.replace('https://', '')}/api/v1/ivr/stream"
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect>
    <Stream url="{stream_url}">
      <Parameter name="From" value="{from_number}"/>
      <Parameter name="CallSid" value="{call_sid}"/>
    </Stream>
  </Connect>
</Response>"""
    return PlainTextResponse(content=twiml, media_type="application/xml")


# ── WebSocket: Twilio Media Streams handler ───────────────────────────────────

@router.websocket("/stream")
async def media_stream(websocket: WebSocket):
    """
    Twilio Media Streams WebSocket.
    Receives 20ms μ-law audio chunks, runs streaming STT+LLM+TTS pipeline,
    sends audio response back to farmer.
    """
    await websocket.accept()
    logger.info("Media stream WebSocket accepted")
    try:
        await handle_media_stream(websocket)
    except WebSocketDisconnect:
        logger.info("Media stream WebSocket disconnected by client")
    except Exception as exc:
        logger.error(f"Media stream error: {exc}", exc_info=True)
    finally:
        try:
            await websocket.close()
        except Exception:
            pass


# ── TwiML: Status callback ────────────────────────────────────────────────────

@router.post("/status", response_class=PlainTextResponse,
             summary="Twilio call status callback")
async def call_status(request: Request):
    """Log call completion events for billing/analytics."""
    form = await request.form()
    call_sid    = form.get("CallSid", "unknown")
    status      = form.get("CallStatus", "unknown")
    duration    = form.get("CallDuration", "0")
    from_number = form.get("From", "")

    logger.info(f"Call status: {call_sid} → {status} ({duration}s) from {from_number}")

    # Store for analytics
    try:
        import redis.asyncio as aioredis
        import json, time
        r = aioredis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))
        await r.lpush("call_log", json.dumps({
            "call_sid": call_sid,
            "status": status,
            "duration_s": int(duration),
            "from": from_number,
            "ts": time.time(),
        }))
        await r.ltrim("call_log", 0, 99999)
        await r.aclose()
    except Exception as exc:
        logger.warning(f"Call log write failed: {exc}")

    return PlainTextResponse(content="OK")


# ── Health check for IVR subsystem ───────────────────────────────────────────

@router.get("/transfer", response_class=PlainTextResponse,
            summary="TwiML to transfer call to human agent")
async def transfer_call(agent: str = ""):
    """Returns TwiML <Dial> to connect farmer to a human agent."""
    number = agent or os.getenv("AGENT_PHONE", "")
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Dial timeout="30" callerId="{os.getenv('TWILIO_PHONE_NUMBER', '')}">
    <Number>{number}</Number>
  </Dial>
  <Say>Sorry, our specialist is unavailable. Please call back later.</Say>
</Response>"""
    return PlainTextResponse(content=twiml, media_type="application/xml")



async def ivr_health():
    return {
        "status": "ok",
        "streaming_endpoint": f"{BASE_URL}/api/v1/ivr/stream",
        "twiml_endpoint": f"{BASE_URL}/api/v1/ivr/incoming",
        "twilio_configured": bool(TWILIO_ACCOUNT_SID),
    }
