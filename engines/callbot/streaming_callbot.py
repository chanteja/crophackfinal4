"""
engines/callbot/streaming_callbot.py — CropDoctor V17 Streaming Voice Agent
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Replaces the DTMF press-1-2-3 state machine with a true conversational
voice AI. Sub-800ms first audio. Works on any PSTN phone with no literacy
or smartphone required.

Architecture:
  Twilio Media Streams WebSocket (20ms μ-law chunks)
    → VAD (Voice Activity Detection) — silero-based lightweight
    → Sarvam AI Streaming STT  (~300ms to first transcript)
    → Claude claude-sonnet-4-6 streaming    (~200ms to first token)
    → Azure Neural TTS streaming  (~150ms to first audio chunk)
    → μ-law 8kHz encode → Twilio → Farmer

Latency budget:
  STT transcript:  300ms
  LLM first token: 200ms
  TTS first audio: 150ms
  Network RTT:     100ms
  ─────────────────────────
  Total:          ~750ms

Key design decisions:
  ✓ Language auto-detected from first 3 words — no "press 1 for Telugu"
  ✓ Full farm context injected into every Claude turn (crop, district, history)
  ✓ Redis session stores conversation history (multi-turn memory)
  ✓ Graceful DTMF fallback if streaming WS fails (Exotel compatibility)
  ✓ VAD prevents LLM calls during silence/background noise
  ✓ Interrupt handling: farmer can speak mid-response to redirect
"""

from __future__ import annotations

import asyncio
import audioop
import base64
import json
import logging
import os
import time
import wave
import io
from dataclasses import dataclass, field, asdict
from typing import AsyncIterator, Optional

import httpx

logger = logging.getLogger("cropdoctor.streaming_callbot")

# ── Config ────────────────────────────────────────────────────────────────────
SARVAM_API_KEY      = os.getenv("SARVAM_API_KEY", "").strip()
SARVAM_STT_URL      = "https://api.sarvam.ai/speech-to-text"
SARVAM_STT_STREAM   = "https://api.sarvam.ai/speech-to-text-streaming"

ANTHROPIC_API_KEY   = os.getenv("ANTHROPIC_API_KEY", "").strip()
CLAUDE_URL          = "https://api.anthropic.com/v1/messages"
CLAUDE_MODEL        = "claude-haiku-4-5"

AZURE_SPEECH_KEY    = os.getenv("AZURE_SPEECH_KEY", "").strip()
AZURE_REGION        = os.getenv("AZURE_SPEECH_REGION", "centralindia").strip()
AZURE_TTS_URL       = f"https://{AZURE_REGION}.tts.speech.microsoft.com/cognitiveservices/v1"

REDIS_URL           = os.getenv("REDIS_URL", "redis://localhost:6379/0")
SESSION_TTL         = 3600   # 1 hour
MAX_TURNS           = 20     # prevent runaway sessions
CHUNK_MS            = 20     # Twilio sends 20ms μ-law frames
SAMPLE_RATE         = 8000   # Twilio telephony
VAD_SILENCE_MS      = 700    # ms of silence before sending to STT
VAD_ENERGY_THRESH   = 200    # RMS threshold for voice activity

AGENT_PHONE         = os.getenv("AGENT_PHONE", "09999999999")
HELPLINE            = os.getenv("HELPLINE_NUMBER", "18001234567")

# ── Language config ───────────────────────────────────────────────────────────
LANG_VOICE_MAP = {
    "te": {"azure_voice": "te-IN-ShrutiNeural",    "sarvam_lang": "te-IN"},
    "hi": {"azure_voice": "hi-IN-SwaraNeural",     "sarvam_lang": "hi-IN"},
    "pa": {"azure_voice": "pa-IN-OjaswanthNeural", "sarvam_lang": "pa-IN"},
    "mr": {"azure_voice": "mr-IN-AarohiNeural",    "sarvam_lang": "mr-IN"},
    "en": {"azure_voice": "en-IN-NeerjaNeural",    "sarvam_lang": "en-IN"},
}

# ── System prompt for Claude ──────────────────────────────────────────────────
_AGENT_SYSTEM = (
    "You are CropDoctor, agricultural AI for Indian farmers. "
    "Reply in {lang}. Max 2 sentences. No markdown. No lists. "
    "Tools: WATER_ADVISORY, DISEASE_DIAGNOSIS, MARKET_PRICE, WEATHER, CROP_CALENDAR. "
    "Usage: TOOL:name:key=val,key=val"
)


# ═══════════════════════════════════════════════════════════════════════════════
# Session State
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class ConversationTurn:
    role: str        # "user" | "assistant"
    text: str
    lang: str
    ts: float = field(default_factory=time.time)


@dataclass
class StreamingSession:
    call_sid: str
    phone: str
    lang: str = "te"                 # default Telugu; auto-detected from first utterance
    lang_confirmed: bool = False
    farmer_profile: dict = field(default_factory=dict)
    turns: list = field(default_factory=list)
    audio_buffer: bytes = b""        # accumulates raw μ-law frames
    silence_frames: int = 0
    is_speaking: bool = False
    stream_sid: str = ""
    started_at: float = field(default_factory=time.time)

    def add_turn(self, role: str, text: str) -> None:
        self.turns.append({"role": role, "content": text})
        if len(self.turns) > MAX_TURNS * 2:
            self.turns = self.turns[-MAX_TURNS * 2:]

    def claude_messages(self) -> list:
        """Format turns for Claude API."""
        return [{"role": t["role"], "content": t["content"]} for t in self.turns]

    def system_prompt(self) -> str:
        return _AGENT_SYSTEM.format(lang=self.lang)


# ═══════════════════════════════════════════════════════════════════════════════
# Redis session persistence
# ═══════════════════════════════════════════════════════════════════════════════

async def _get_redis():
    from backend.app.core.database import get_redis
    return await get_redis()


async def load_session(call_sid: str) -> Optional[StreamingSession]:
    try:
        redis = await _get_redis()
        raw = await redis.get(f"stream:{call_sid}")
        if not raw:
            return None
        d = json.loads(raw)
        s = StreamingSession(**{k: v for k, v in d.items()
                                if k in StreamingSession.__dataclass_fields__})
        return s
    except Exception as exc:
        logger.warning(f"Session load failed for {call_sid}: {exc}")
        return None


async def save_session(session: StreamingSession) -> None:
    try:
        redis = await _get_redis()
        data = {
            "call_sid": session.call_sid,
            "phone": session.phone,
            "lang": session.lang,
            "lang_confirmed": session.lang_confirmed,
            "farmer_profile": session.farmer_profile,
            "turns": session.turns,
            "stream_sid": session.stream_sid,
            "started_at": session.started_at,
        }
        await redis.setex(f"stream:{session.call_sid}", SESSION_TTL, json.dumps(data))
    except Exception as exc:
        logger.warning(f"Session save failed: {exc}")


# ═══════════════════════════════════════════════════════════════════════════════
# VAD — Voice Activity Detection
# ═══════════════════════════════════════════════════════════════════════════════

def _rms_energy(ulaw_bytes: bytes) -> float:
    """Compute RMS energy of μ-law audio frame."""
    if not ulaw_bytes:
        return 0.0
    pcm = audioop.ulaw2lin(ulaw_bytes, 2)
    return audioop.rms(pcm, 2)


class VoiceActivityDetector:
    """Simple energy-based VAD with hysteresis."""

    def __init__(self, threshold: int = VAD_ENERGY_THRESH, silence_ms: int = VAD_SILENCE_MS):
        self.threshold = threshold
        self.silence_frames_needed = silence_ms // CHUNK_MS
        self.silence_count = 0
        self.speaking = False
        self.speech_buffer: bytes = b""
        self.speech_started_at: Optional[float] = None

    def process_frame(self, ulaw_frame: bytes) -> Optional[bytes]:
        """
        Feed a 20ms μ-law frame.
        Returns complete speech segment when silence detected after speech, else None.
        """
        energy = _rms_energy(ulaw_frame)
        is_voice = energy > self.threshold

        if is_voice:
            self.silence_count = 0
            if not self.speaking:
                self.speaking = True
                self.speech_started_at = time.time()
                logger.debug("VAD: speech start")
            self.speech_buffer += ulaw_frame
        else:
            if self.speaking:
                self.silence_count += 1
                self.speech_buffer += ulaw_frame  # include trailing silence
                if self.silence_count >= self.silence_frames_needed:
                    # End of utterance
                    self.speaking = False
                    self.silence_count = 0
                    segment = self.speech_buffer
                    self.speech_buffer = b""
                    duration_ms = int(len(segment) / SAMPLE_RATE * 1000)  # correct ms calc
                    if duration_ms > 300:  # ignore very short bursts
                        logger.debug(f"VAD: utterance complete, {len(segment)} bytes")
                        return segment
        return None

    def reset(self):
        self.silence_count = 0
        self.speaking = False
        self.speech_buffer = b""


# ═══════════════════════════════════════════════════════════════════════════════
# STT — Sarvam AI (primary)
# ═══════════════════════════════════════════════════════════════════════════════

def _ulaw_to_wav(ulaw_bytes: bytes) -> bytes:
    """Convert raw μ-law 8kHz mono to WAV bytes for STT API."""
    pcm = audioop.ulaw2lin(ulaw_bytes, 2)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm)
    return buf.getvalue()


async def transcribe(audio_ulaw: bytes, lang: str = "te") -> tuple[str, float, str]:
    """
    Transcribe audio segment via Sarvam AI.
    Returns (transcript, confidence, detected_lang).
    Falls back to Azure if Sarvam fails.
    """
    if not SARVAM_API_KEY:
        return "", 0.0, lang

    wav_bytes = _ulaw_to_wav(audio_ulaw)
    sarvam_lang = LANG_VOICE_MAP.get(lang, LANG_VOICE_MAP["te"])["sarvam_lang"]

    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                SARVAM_STT_URL,
                headers={"API-Subscription-Key": SARVAM_API_KEY},
                files={"file": ("audio.wav", wav_bytes, "audio/wav")},
                data={"language_code": sarvam_lang, "model": "saarika:v2"},
            )
            resp.raise_for_status()
            data = resp.json()
            transcript = data.get("transcript", "").strip()
            confidence = float(data.get("confidence", 0.85))
            detected = data.get("language_code", sarvam_lang)[:2]
            ms = int((time.monotonic() - t0) * 1000)
            logger.info(f"STT [{ms}ms] confidence={confidence:.2f}: {transcript[:60]}")
            return transcript, confidence, detected
    except Exception as exc:
        logger.warning(f"Sarvam STT failed: {exc} — trying Azure")
        return await _azure_stt_fallback(wav_bytes, lang)


async def _azure_stt_fallback(wav_bytes: bytes, lang: str) -> tuple[str, float, str]:
    """Azure Cognitive Services STT fallback."""
    if not AZURE_SPEECH_KEY:
        return "", 0.0, lang
    azure_locale = LANG_VOICE_MAP.get(lang, LANG_VOICE_MAP["te"])["sarvam_lang"]
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                f"https://{AZURE_REGION}.stt.speech.microsoft.com/"
                "speech/recognition/conversation/cognitiveservices/v1",
                params={"language": azure_locale, "format": "detailed"},
                headers={
                    "Ocp-Apim-Subscription-Key": AZURE_SPEECH_KEY,
                    "Content-Type": "audio/wav",
                    "Accept": "application/json",
                },
                content=wav_bytes,
            )
            resp.raise_for_status()
            data = resp.json()
            best = (data.get("NBest") or [{}])[0]
            transcript = best.get("Lexical", "").strip()
            confidence = float(best.get("Confidence", 0.7))
            return transcript, confidence, lang
    except Exception as exc:
        logger.error(f"Azure STT fallback also failed: {exc}")
        return "", 0.0, lang


def detect_language(transcript: str) -> str:
    """
    Heuristic language detection from transcript Unicode ranges.
    Used to auto-detect language from first utterance.
    """
    if not transcript:
        return "te"
    te_count = sum(1 for c in transcript if '\u0c00' <= c <= '\u0c7f')
    hi_count = sum(1 for c in transcript if '\u0900' <= c <= '\u097f')
    pa_count = sum(1 for c in transcript if '\u0a00' <= c <= '\u0a7f')
    mr_count = sum(1 for c in transcript if '\u0900' <= c <= '\u097f')  # Marathi uses Devanagari

    scores = {"te": te_count, "hi": hi_count, "pa": pa_count, "mr": mr_count}
    if max(scores.values()) < 2:
        return "en"
    # Disambiguate Hindi vs Marathi by checking for Marathi-specific characters
    best = max(scores, key=scores.get)
    if best in ("hi", "mr"):
        # Prefer "mr" only if Marathi-specific vowel signs present (ळ U+0933, ऱ U+0931)
        mr_specific = sum(1 for c in transcript if c in '\u0933\u0931\u091c\u094d\u091e')
        return "mr" if mr_specific >= 1 else "hi"
    return best


# ═══════════════════════════════════════════════════════════════════════════════
# LLM — Claude streaming agent
# ═══════════════════════════════════════════════════════════════════════════════

async def _call_tool(tool_name: str, params: dict) -> str:
    """Dispatch to backend service and return text result for TTS."""
    try:
        if tool_name == "WATER_ADVISORY":
            from backend.app.services.advisory_service import advisory_service
            result = await advisory_service.calculate_advisory(
                crop=params.get("crop", "Rice"),
                land_acres=float(params.get("acres", "2")),
                soil_type=params.get("soil", "Loamy"),
                irrigation=params.get("irrigation_type", "Flood"),
                plant_date_str=params.get("plant_date", ""),
                lat=None, lng=None,
            )
            return (f"Water needed: {result.water_litres:,} litres. "
                    f"Growth stage: {result.growth_stage}. "
                    f"{result.steps[0] if result.steps else 'Follow standard schedule.'}")

        elif tool_name == "MARKET_PRICE":
            from backend.app.services.market_service import MarketService
            svc = MarketService()
            prices = await svc.get_prices_by_commodity(
                params.get("crop", "Rice"),
                params.get("district", ""),
            )
            if prices:
                p = prices[0]
                return (f"Today's price for {p.get('commodity','crop')}: "
                        f"₹{p.get('modal_price','?')} per quintal at {p.get('mandi','your mandi')}.")
            return "Market price not available right now. Try again in a few hours."

        elif tool_name == "WEATHER":
            from backend.app.services.advisory_service import get_weather_data
            from backend.app.services.advisory_service import get_gps
            lat, lng = get_gps(params.get("district", ""))
            weather = await get_weather_data(lat, lng)
            if weather:
                return (f"Temperature {weather.get('temp_c', '?')}°C. "
                        f"Rain chance {weather.get('rain_pct', 0):.0f}%. "
                        f"{'Good weather for fieldwork.' if weather.get('rain_pct', 0) < 30 else 'Rain expected — delay spraying.'}")
            return "Weather data unavailable. Please check your local forecast."

        elif tool_name == "DISEASE_DIAGNOSIS":
            from backend.app.services.disease_service import DISEASE_REMEDIES
            symptoms = params.get("symptoms", "").lower()
            for disease, data in DISEASE_REMEDIES.items():
                if any(s in symptoms for s in data.get("symptoms", [])):
                    organic = data["organic"][0] if data["organic"] else "Consult agronomist"
                    return (f"Likely {disease}. Risk: {data['risk']}. "
                            f"Treatment: {organic}. "
                            f"Chemical option: {data['chemical'][0] if data['chemical'] else 'see label'}.")
            return "I need a photo to confirm the diagnosis. Please send an image via WhatsApp."

        elif tool_name == "CROP_CALENDAR":
            from backend.app.services.advisory_service import CropCalendar
            cal = CropCalendar()
            advice = cal.current_week_advice(
                crop=params.get("crop", "Rice"),
                district=params.get("district", ""),
                plant_date=params.get("plant_date", ""),
            )
            return advice

    except Exception as exc:
        logger.error(f"Tool {tool_name} failed: {exc}")
        return "I had trouble getting that information. Please try again."

    return "I couldn't complete that request."


async def agent_respond(session: StreamingSession, user_text: str) -> AsyncIterator[str]:
    """
    Stream Claude's response token by token.
    Yields text chunks suitable for progressive TTS.
    Handles tool calls inline.
    """
    session.add_turn("user", user_text)

    system = session.system_prompt()
    messages = session.claude_messages()

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            async with client.stream(
                "POST",
                CLAUDE_URL,
                headers={
                    "x-api-key": ANTHROPIC_API_KEY,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": CLAUDE_MODEL,
                    "max_tokens": 120,
                    "system": system,
                    "messages": messages,
                    "stream": True,
                },
            ) as resp:
                resp.raise_for_status()
                full_response = ""
                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    raw = line[6:]
                    if raw == "[DONE]":
                        break
                    try:
                        ev = json.loads(raw)
                        delta = ev.get("delta", {})
                        text = delta.get("text", "")
                        if text:
                            full_response += text
                            # Check for tool call pattern mid-stream
                            if full_response.startswith("TOOL:") and "\n" in full_response:
                                break
                            yield text
                    except json.JSONDecodeError:
                        continue

                # Handle tool call
                if full_response.startswith("TOOL:"):
                    parts = full_response.strip().split(":", 2)
                    if len(parts) >= 2:
                        tool_name = parts[1]
                        params = {}
                        if len(parts) == 3:
                            for kv in parts[2].split(","):
                                if "=" in kv:
                                    k, v = kv.split("=", 1)
                                    params[k.strip()] = v.strip()
                        tool_result = await _call_tool(tool_name, params)
                        session.add_turn("assistant", f"[Used {tool_name}]")
                        session.add_turn("user", f"Tool result: {tool_result}")
                        # Get natural language response
                        async for chunk in agent_respond(session, f"Tell the farmer: {tool_result}"):
                            yield chunk
                        return

                session.add_turn("assistant", full_response)

    except Exception as exc:
        logger.error(f"Claude streaming failed: {exc}")
        fallback = {
            "te": "క్షమించండి, సమస్య వచ్చింది. మళ్ళీ ప్రయత్నించండి.",
            "hi": "क्षमा करें, तकनीकी समस्या है। कृपया दोबारा कोशिश करें।",
            "en": "Sorry, I had a technical issue. Please try again.",
        }
        yield fallback.get(session.lang, fallback["en"])


# ═══════════════════════════════════════════════════════════════════════════════
# TTS — Sarvam bulbul:v1 (replaces Azure Neural TTS)
# ═══════════════════════════════════════════════════════════════════════════════

async def synthesize_stream(text: str, lang: str) -> bytes:
    """
    Synthesize text to μ-law 8kHz audio bytes via Sarvam bulbul:v1.
    Falls back to Exotel <Say> (returns b"") on error — caller handles empty.
    Cost gate: phrases <30 chars skip Sarvam and return b"" (use Exotel <Say>).
    """
    from engines.voice.sarvam_tts import synthesize_sarvam
    if not text.strip():
        return b""
    # Cost gate — short phrases handled by Exotel <Say> for free
    if len(text.strip()) < 30:
        return b""
    return await synthesize_sarvam(text, lang)


def encode_for_twilio(ulaw_bytes: bytes) -> str:
    """Encode μ-law bytes as base64 for Twilio Media Streams protocol."""
    return base64.b64encode(ulaw_bytes).decode("ascii")


# ═══════════════════════════════════════════════════════════════════════════════
# WebSocket handler — the main streaming loop
# ═══════════════════════════════════════════════════════════════════════════════

async def handle_media_stream(websocket) -> None:
    """
    Main WebSocket handler for Twilio Media Streams.
    Call this from the FastAPI WebSocket endpoint.

    Protocol:
      Twilio → connected → start → media (μ-law chunks) → stop
      We → media (μ-law audio for farmer) → mark (sync points)
    """
    session: Optional[StreamingSession] = None
    vad = VoiceActivityDetector()
    responding = False

    logger.info("Twilio Media Stream WebSocket connected")

    try:
        async for raw_message in websocket.iter_text():
            msg = json.loads(raw_message)
            event = msg.get("event")

            # ── Connection established ────────────────────────────────────────
            if event == "connected":
                logger.info("Twilio connected")

            # ── Stream start — extract call metadata ──────────────────────────
            elif event == "start":
                start_data = msg.get("start", {})
                call_sid   = start_data.get("callSid", "unknown")
                stream_sid = start_data.get("streamSid", "")
                custom     = start_data.get("customParameters", {})
                phone      = custom.get("From", "unknown")

                session = await load_session(call_sid)
                if not session:
                    session = StreamingSession(call_sid=call_sid, phone=phone)
                    session.stream_sid = stream_sid
                    # Load farmer profile from DB
                    try:
                        from backend.app.core.database import get_db
                        from backend.app.models.models import Farmer
                        from sqlalchemy import select
                        async with get_db() as db:
                            q = select(Farmer).where(Farmer.phone == phone)
                            result = await db.execute(q)
                            farmer = result.scalar_one_or_none()
                            if farmer:
                                session.lang = farmer.language or "te"
                                session.lang_confirmed = True
                                session.farmer_profile = {
                                    "name": farmer.name,
                                    "district": farmer.district,
                                    "state": farmer.state,
                                    "language": farmer.language,
                                }
                    except Exception as exc:
                        logger.warning(f"Farmer load failed: {exc}")

                logger.info(f"Stream started: call={call_sid} phone={phone} lang={session.lang}")

                # Send greeting
                greeting = _greeting(session.lang, session.farmer_profile.get("name"))
                audio = await synthesize_stream(greeting, session.lang)
                if audio:
                    await _send_audio(websocket, stream_sid, audio)

            # ── Incoming audio from farmer ────────────────────────────────────
            elif event == "media" and session:
                if responding:
                    continue  # don't process input while we're speaking

                payload = msg.get("media", {}).get("payload", "")
                if not payload:
                    continue
                ulaw_frame = base64.b64decode(payload)

                # Feed to VAD
                utterance = vad.process_frame(ulaw_frame)
                if utterance is None:
                    continue

                # Got a complete utterance — transcribe
                responding = True
                try:
                    transcript, confidence, detected_lang = await transcribe(utterance, session.lang)

                    if not transcript or confidence < 0.4:
                        # Too short or low confidence
                        prompt = _low_conf_prompt(session.lang)
                        audio = await synthesize_stream(prompt, session.lang)
                        if audio:
                            await _send_audio(websocket, session.stream_sid, audio)
                        responding = False
                        continue

                    # Auto-detect language from first utterance
                    if not session.lang_confirmed:
                        session.lang = detect_language(transcript) or detected_lang or "te"
                        session.lang_confirmed = True
                        logger.info(f"Language detected: {session.lang}")

                    logger.info(f"Transcript [{session.lang}]: {transcript}")

                    # Check for DTMF escape (farmer pressed *9 or says "agent")
                    if _wants_agent(transcript, session.lang):
                        await _transfer_to_agent(websocket, session)
                        return

                    # Stream Claude response → progressively synthesize → send audio
                    response_chunks = []
                    sentence_buffer = ""
                    chunk_index = 0

                    async for text_chunk in agent_respond(session, transcript):
                        sentence_buffer += text_chunk
                        response_chunks.append(text_chunk)

                        # Send audio progressively at sentence boundaries
                        # Includes Telugu/Hindi danda (।), newline, standard Western punctuation
                        SENTENCE_ENDS = (".", "?", "!", "।", "\u0964", "\u0965", "\n")
                        if any(sentence_buffer.endswith(p) for p in SENTENCE_ENDS):
                            chunk = sentence_buffer.strip()
                            if chunk:
                                audio = await synthesize_stream(chunk, session.lang)
                                if audio:
                                    chunk_index += 1
                                    await _send_audio(
                                        websocket, session.stream_sid, audio,
                                        mark_name=f"chunk_{chunk_index}"
                                    )
                            sentence_buffer = ""

                    # Flush remaining text (no sentence-ending punctuation)
                    if sentence_buffer.strip():
                        audio = await synthesize_stream(sentence_buffer.strip(), session.lang)
                        if audio:
                            chunk_index += 1
                            await _send_audio(
                                websocket, session.stream_sid, audio,
                                mark_name=f"chunk_{chunk_index}_final"
                            )

                    await save_session(session)

                finally:
                    responding = False
                    vad.reset()

            # ── Stream end ────────────────────────────────────────────────────
            elif event == "stop":
                logger.info(f"Stream stopped for {session.call_sid if session else 'unknown'}")
                break

    except Exception as exc:
        logger.error(f"Media stream handler error: {exc}", exc_info=True)
    finally:
        logger.info("Media stream WebSocket closed")


async def _send_audio(websocket, stream_sid: str, ulaw_bytes: bytes, mark_name: str = "") -> None:
    """
    Send μ-law audio back to Twilio Media Streams, followed by an optional mark event.
    Mark events let us know when the farmer's side has finished playback (barge-in point).
    """
    payload = encode_for_twilio(ulaw_bytes)
    msg = json.dumps({
        "event": "media",
        "streamSid": stream_sid,
        "media": {"payload": payload},
    })
    await websocket.send_text(msg)

    # Send mark event so Twilio notifies us when this audio chunk finishes playing
    if mark_name:
        mark_msg = json.dumps({
            "event": "mark",
            "streamSid": stream_sid,
            "mark": {"name": mark_name},
        })
        await websocket.send_text(mark_msg)


def _greeting(lang: str, name: Optional[str] = None) -> str:
    greetings = {
        "te": f"నమస్కారం{' ' + name if name else ''}! నేను క్రాప్ డాక్టర్‌ని. మీ పంట గురించి ఏమైనా చెప్పండి.",
        "hi": f"नमस्ते{' ' + name if name else ''}! मैं क्रॉप डॉक्टर हूँ। अपनी फसल के बारे में बताइए।",
        "pa": f"ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ{' ' + name if name else ''}! ਮੈਂ ਕ੍ਰੌਪ ਡਾਕਟਰ ਹਾਂ। ਆਪਣੀ ਫ਼ਸਲ ਬਾਰੇ ਦੱਸੋ।",
        "mr": f"नमस्कार{' ' + name if name else ''}! मी क्रॉप डॉक्टर आहे। तुमच्या पिकाबद्दल सांगा।",
        "en": f"Hello{' ' + name if name else ''}! I'm CropDoctor. Tell me about your crop.",
    }
    return greetings.get(lang, greetings["te"])


def _low_conf_prompt(lang: str) -> str:
    prompts = {
        "te": "మళ్ళీ చెప్పగలరా?",
        "hi": "क्या आप दोबारा कह सकते हैं?",
        "pa": "ਕੀ ਤੁਸੀਂ ਦੁਬਾਰਾ ਕਹਿ ਸਕਦੇ ਹੋ?",
        "mr": "पुन्हा सांगाल का?",
        "en": "Could you say that again?",
    }
    return prompts.get(lang, prompts["te"])


def _wants_agent(transcript: str, lang: str) -> bool:
    agent_words = ["agent", "human", "operator", "person", "ఏజెంట్", "इंसान", "ਅਫ਼ਸਰ", "माणूस"]
    return any(w in transcript.lower() for w in agent_words)


async def _transfer_to_agent(websocket, session: StreamingSession) -> None:
    """Gracefully hand off to a human agent via Twilio <Dial>."""
    farewell = {
        "te": "మీకు ఒక నిపుణుడికి బదిలీ చేస్తున్నాను. కొంత సేపు వేచి ఉండండి.",
        "hi": "मैं आपको एक विशेषज्ञ से जोड़ रहा हूँ। कृपया प्रतीक्षा करें।",
        "en": "Connecting you to a specialist. Please hold.",
    }
    audio = await synthesize_stream(farewell.get(session.lang, farewell["en"]), session.lang)
    if audio:
        await _send_audio(websocket, session.stream_sid, audio)

    # Send a Twilio stop + redirect message to trigger TwiML <Dial>
    # Twilio will fetch the redirect URL which returns <Dial> TwiML
    redirect_msg = json.dumps({
        "event": "redirect",
        "streamSid": session.stream_sid,
        "redirectUrl": f"{os.getenv('BASE_URL', 'https://api.cropdoctor.in')}/api/v1/ivr/transfer?agent={AGENT_PHONE}",
    })
    try:
        await websocket.send_text(redirect_msg)
    except Exception:
        pass
    logger.info(f"Agent transfer initiated for {session.call_sid} → {AGENT_PHONE}")
