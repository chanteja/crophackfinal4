"""
backend/app/api/v1/endpoints/ivr.py — CropDoctor V15 IVR Endpoints
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Exotel webhook handlers for the DTMF-first IVR state machine.
All responses are ExoML (XML). No LPG routes in V12.

Endpoints:
  POST /api/v1/ivr/inbound                    — new call arrives
  POST /api/v1/ivr/language                   — language selection digit
  POST /api/v1/ivr/menu                       — main menu digit
  POST /api/v1/ivr/confirm                    — intent confirmation digit
  POST /api/v1/ivr/collect/{intent}/{slot}    — DTMF slot collection
  POST /api/v1/ivr/confirm_all/{intent}       — final slot summary confirm
  POST /api/v1/ivr/process                    — fire backend compute
  POST /api/v1/ivr/result_action              — post-result navigation
  POST /api/v1/ivr/voice                      — voice recording (diag "other" only)
  POST /api/v1/ivr/image                      — crop image upload webhook
  POST /api/v1/ivr/status                     — Exotel call status events
"""

import logging
import urllib.parse
from typing import Optional
from xml.etree import ElementTree as ET

from fastapi import APIRouter, BackgroundTasks, Form, Request, Response

from engines.callbot.callbot_engine import (
    SessionState,
    exotel_record,
    handle_confirm,
    handle_confirm_all,
    handle_inbound,
    handle_language,
    handle_menu,
    handle_collect_slot,
    handle_process,
    handle_result_action,
    handle_voice_turn,
    VOICE_FALLBACK_PROMPT,
)
from engines.vision.vision_engine import dispatch_upload_url
from backend.app.workers.tasks import deliver_sms, process_image_async
from backend.app.core.events import make_event, publish_event
from backend.app.core.events import (
    SESSION_STARTED, LANG_SELECTED, INTENT_CONFIRMED,
    RESULT_DELIVERED, CALL_ENDED, IMAGE_RECEIVED,
)

router = APIRouter()
logger = logging.getLogger("cropdoctor.ivr")


# ── XML helper ────────────────────────────────────────────────────────────────

def _dict_to_xml(d: dict) -> str:
    """Convert Exotel response dict to ExoML XML string."""
    def _build(parent, obj):
        if isinstance(obj, dict):
            for key, val in obj.items():
                if key.startswith("@"):
                    parent.set(key[1:], str(val))
                elif key == "#text":
                    parent.text = str(val)
                else:
                    child = ET.SubElement(parent, key)
                    _build(child, val)
        elif isinstance(obj, list):
            for item in obj:
                _build(parent, item)
        else:
            parent.text = str(obj)

    root_key = next(iter(d))
    root = ET.Element(root_key)
    _build(root, d[root_key])
    return ET.tostring(root, encoding="unicode", xml_declaration=False)


def xml_response(d: dict) -> Response:
    return Response(content=_dict_to_xml(d), media_type="application/xml")


def _build_sms_summary(state: SessionState) -> str:
    """Build SMS body from completed session state."""
    intent = state.intent
    slots  = state.slots
    if intent == "watr" and slots.get("crop"):
        return (
            f"CropDoctor Water Advisory\n"
            f"Crop: {slots.get('crop','?')}\n"
            f"Acres: {slots.get('acres','?')}\n"
            f"Soil: {slots.get('soil','?')}\n"
            f"Report: cropdoctor.app/report/{state.call_sid}"
        )
    if intent == "diag" and slots.get("crop"):
        return (
            f"CropDoctor Diagnosis\n"
            f"Crop: {slots.get('crop','?')}\n"
            f"Symptom: {slots.get('symptom','?')}\n"
            f"Report: cropdoctor.app/diag/{state.call_sid}"
        )
    if intent == "mrkt":
        return "CropDoctor: Market prices sent. Visit cropdoctor.app/market for full list."
    return ""


# ── POST /api/v1/ivr/inbound ──────────────────────────────────────────────────

@router.post("/inbound")
async def ivr_inbound(
    CallSid:   str           = Form(...),
    From:      str           = Form(...),
    Direction: str           = Form("inbound"),
    Token:     Optional[str] = Form(None),
):
    """Entry point — always plays language selection first."""
    logger.info(f"Inbound call: sid={CallSid} from={From}")
    response = await handle_inbound(call_sid=CallSid, caller=From, session_token=Token)
    # V15: publish SESSION_STARTED event for real-time dashboard
    try:
        from backend.app.core.database import get_redis
        redis = await get_redis()
        await publish_event(redis, make_event(
            SESSION_STARTED, "ivr", CallSid, From, "unknown", "",
            {"direction": Direction},
        ))
    except Exception as _evt_exc:
        logger.debug(f"Event publish skipped: {_evt_exc}")
    return xml_response(response)


# ── POST /api/v1/ivr/language ─────────────────────────────────────────────────

@router.post("/language")
async def ivr_language(
    CallSid: str = Form(...),
    From:    str = Form(...),
    Digits:  str = Form(""),
    token:   str = Form(""),
):
    """Language selection: 1=Telugu, 2=Hindi, 3=English."""
    logger.info(f"Language: sid={CallSid} digit={Digits!r}")
    response = await handle_language(CallSid, From, Digits, token)
    return xml_response(response)


# ── POST /api/v1/ivr/menu ─────────────────────────────────────────────────────

@router.post("/menu")
async def ivr_menu(
    CallSid:          str           = Form(...),
    From:             str           = Form(...),
    Digits:           str           = Form(""),
    token:            str           = Form(""),
    background_tasks: BackgroundTasks = None,
):
    """Main menu: 1=water, 2=diag, 3=market, 4=weather, 0=repeat, 9=language."""
    logger.info(f"Menu: sid={CallSid} digit={Digits!r}")
    response = await handle_menu(CallSid, From, Digits, token)

    # Dispatch WhatsApp upload URL in background for crop diagnosis flow
    if Digits == "2" and background_tasks:
        state = await SessionState.load(token, CallSid, From)
        background_tasks.add_task(dispatch_upload_url, From, CallSid, state.lang)

    return xml_response(response)


# ── POST /api/v1/ivr/confirm ──────────────────────────────────────────────────

@router.post("/confirm")
async def ivr_confirm(
    CallSid: str = Form(...),
    From:    str = Form(...),
    Digits:  str = Form(""),
    token:   str = Form(""),
):
    """Confirm selected intent: 1=proceed, 2=change."""
    logger.info(f"Confirm: sid={CallSid} digit={Digits!r}")
    response = await handle_confirm(CallSid, From, Digits, token)
    return xml_response(response)


# ── POST /api/v1/ivr/collect/{intent}/{slot} ──────────────────────────────────

@router.post("/collect/{intent}/{slot}")
async def ivr_collect(
    intent:  str,
    slot:    str,
    CallSid: str = Form(...),
    From:    str = Form(...),
    Digits:  str = Form(""),
    token:   str = Form(""),
):
    """DTMF collection for a single slot in the pipeline."""
    logger.info(f"Collect: sid={CallSid} intent={intent} slot={slot} digit={Digits!r}")
    response = await handle_collect_slot(CallSid, From, Digits, intent, slot, token)
    return xml_response(response)


# ── POST /api/v1/ivr/confirm_all/{intent} ────────────────────────────────────

@router.post("/confirm_all/{intent}")
async def ivr_confirm_all(
    intent:  str,
    CallSid: str = Form(...),
    From:    str = Form(...),
    Digits:  str = Form(""),
    token:   str = Form(""),
):
    """Final slot summary confirmation: 1=compute, 2=restart."""
    logger.info(f"ConfirmAll: sid={CallSid} intent={intent} digit={Digits!r}")
    response = await handle_confirm_all(CallSid, From, Digits, intent, token)
    return xml_response(response)


# ── POST /api/v1/ivr/process ─────────────────────────────────────────────────

@router.post("/process")
async def ivr_process(
    CallSid:          str           = Form(...),
    From:             str           = Form(...),
    token:            str           = Form(""),
    background_tasks: BackgroundTasks = None,
):
    """Fire backend compute and return result TTS."""
    logger.info(f"Process: sid={CallSid}")
    response = await handle_process(CallSid, From, token)

    # SMS summary as background task
    if background_tasks:
        state = await SessionState.load(token, CallSid, From)
        sms_body = _build_sms_summary(state)
        if sms_body:
            background_tasks.add_task(deliver_sms, From, sms_body, state.lang)

    return xml_response(response)


# ── POST /api/v1/ivr/result_action ───────────────────────────────────────────

@router.post("/result_action")
async def ivr_result_action(
    CallSid:       str           = Form(...),
    From:          str           = Form(...),
    Digits:        str           = Form(""),
    token:         str           = Form(""),
    cached_result: str           = Form(""),
    background_tasks: BackgroundTasks = None,
):
    """
    Post-result navigation.
    1=repeat, 2=main menu, 8=SMS + hangup, 0=agent.
    """
    logger.info(f"ResultAction: sid={CallSid} digit={Digits!r}")
    result_tts = urllib.parse.unquote(cached_result)

    # SMS on key 8
    if Digits == "8" and background_tasks:
        state = await SessionState.load(token, CallSid, From)
        sms_body = _build_sms_summary(state)
        if sms_body:
            background_tasks.add_task(deliver_sms, From, sms_body, state.lang)

    response = await handle_result_action(CallSid, From, Digits, result_tts, token)
    return xml_response(response)


# ── POST /api/v1/ivr/voice ────────────────────────────────────────────────────

@router.post("/voice")
async def ivr_voice(
    CallSid:          str           = Form(...),
    From:             str           = Form(...),
    RecordingUrl:     str           = Form(""),
    token:            str           = Form(""),
    background_tasks: BackgroundTasks = None,
):
    """
    Voice recording handler.
    V12: only reached via crop diagnosis 'other' symptom path.
    """
    logger.info(f"Voice turn: sid={CallSid} url={RecordingUrl[:60] if RecordingUrl else 'none'}")

    if not RecordingUrl:
        state  = await SessionState.load(token, CallSid, From)
        prompt = VOICE_FALLBACK_PROMPT.get(state.lang, VOICE_FALLBACK_PROMPT["en"])
        return xml_response(exotel_record(prompt, f"/api/v1/ivr/voice?token={token}"))

    response, updated_state = await handle_voice_turn(
        call_sid=CallSid,
        caller=From,
        recording_url=RecordingUrl,
        session_token=token,
    )

    if background_tasks and updated_state.slots:
        sms_body = _build_sms_summary(updated_state)
        if sms_body:
            background_tasks.add_task(deliver_sms, From, sms_body, updated_state.lang)

    return xml_response(response)


# ── POST /api/v1/ivr/image ────────────────────────────────────────────────────

@router.post("/image")
async def ivr_image(
    request:          Request,
    background_tasks: BackgroundTasks,
    call_sid:         str = Form(""),
    caller:           str = Form(""),
    token:            str = Form(""),
):
    """
    Crop image upload webhook (WhatsApp media or R2 completion).
    Runs ML diagnosis async and delivers result via SMS.
    """
    content_type = request.headers.get("content-type", "")
    image_bytes: Optional[bytes] = None

    # Allowlisted domains for media URL fetch (prevents SSRF)
    _MEDIA_ALLOWED_HOSTS = {
        "api.twilio.com", "api.exotel.com", "media.exotel.com",
        "lookaside.fbsbx.com",   # WhatsApp Cloud API media
        "mmg.whatsapp.net",
        "media.whatsapp.net",
    }

    if "multipart" in content_type:
        form = await request.form()
        file = form.get("file")
        if file:
            image_bytes = await file.read()
    else:
        try:
            body      = await request.json()
            media_url = (
                body.get("media_url") or
                body.get("entry", [{}])[0]
                    .get("changes", [{}])[0]
                    .get("value", {})
                    .get("messages", [{}])[0]
                    .get("image", {})
                    .get("link", "")
            )
            if media_url:
                import urllib.parse as _up
                parsed = _up.urlparse(media_url)
                host = parsed.hostname or ""
                if not any(host == h or host.endswith("." + h) for h in _MEDIA_ALLOWED_HOSTS):
                    logger.warning(f"Blocked media_url from disallowed host: {host}")
                elif parsed.scheme not in ("https",):
                    logger.warning(f"Blocked non-HTTPS media_url: {media_url[:80]}")
                else:
                    import httpx
                    async with httpx.AsyncClient(timeout=10.0) as c:
                        resp = await c.get(media_url)
                        resp.raise_for_status()
                        image_bytes = resp.content
        except Exception as exc:
            logger.error(f"Image webhook parse error: {exc}")

    if image_bytes:
        import base64 as _b64
        state = await SessionState.load(token, call_sid, caller)
        background_tasks.add_task(
            process_image_async,
            _b64.b64encode(image_bytes).decode(),   # V16 FIX: encode bytes for JSON-safe Celery dispatch
            caller, call_sid, state.lang,
            state.slots.get("crop", ""),
        )
        logger.info(f"Image queued: sid={call_sid} size={len(image_bytes)}B")

    return {"ok": True}


# ── POST /api/v1/ivr/status ───────────────────────────────────────────────────

import json as _json, datetime as _dt, hashlib as _hl


async def _save_call_summary(
    call_sid: str, caller: str,
    status: str, duration_s: int
) -> None:
    """Write structured call summary. Triple-wrapped — never raises."""
    try:
        from engines.callbot.callbot_engine import SessionState
        from backend.app.core.database import get_db, get_redis

        state = await SessionState.load("", call_sid, caller)

        summary = {
            "call_sid":    call_sid,
            "caller_hash": _hl.sha256(caller.encode()).hexdigest()[:16],
            "duration_s":  duration_s,
            "lang":        state.lang,
            "intent":      state.intent,
            "slots":       state.slots,
            "state_final": state.state,
            "call_status": status,
            "ended_at":    _dt.datetime.utcnow().isoformat(),
            "version":     "v19",
        }

        try:
            async with get_db() as db:
                from sqlalchemy import text
                await db.execute(text("""
                    INSERT INTO call_summaries
                    (call_sid, caller_hash, duration_s, lang, intent,
                     slots, state_final, call_status, ended_at, version)
                    VALUES (:call_sid, :caller_hash, :duration_s, :lang,
                            :intent, :slots, :state_final, :call_status,
                            :ended_at, :version)
                    ON CONFLICT (call_sid) DO UPDATE SET
                        call_status = EXCLUDED.call_status,
                        duration_s  = EXCLUDED.duration_s
                """), {**summary, "slots": _json.dumps(state.slots)})
                await db.commit()
        except Exception as db_exc:
            logger.error(f"Summary DB write failed: {db_exc}")
            with open(f"/tmp/summary_{call_sid}.json", "w") as f:
                _json.dump(summary, f)

        try:
            redis = await get_redis()
            await publish_event(redis, make_event(
                CALL_ENDED, "ivr", call_sid, caller, state.lang,
                state.intent, {"duration_s": duration_s, "status": status}
            ))
        except: pass

    except Exception as exc:
        logger.error(f"Summary save outer failed: {exc}")


@router.post("/status")
async def ivr_status(
    background_tasks: BackgroundTasks,
    CallSid:          str           = Form(...),
    CallStatus:       str           = Form(...),
    Duration:         Optional[str] = Form(None),
    From:             Optional[str] = Form(None, alias="From"),
):
    logger.info(f"Call status: sid={CallSid} status={CallStatus} duration={Duration}s")
    background_tasks.add_task(
        _save_call_summary,
        CallSid, From or "", CallStatus, int(Duration or 0)
    )
    return {"ok": True}
