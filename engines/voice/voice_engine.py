"""
engines/voice/voice_engine.py — CropDoctor V15 Voice AI Engine

V15 changes:
  - PRIMARY STT: Sarvam AI saarika:v2 (replaces Deepgram Nova-2 which has no te-IN)
  - SECONDARY STT: Azure Cognitive Services te-IN
  - TERTIARY STT: HF Whisper with explicit language param (was missing → Hindi misclassification)
  - AUDIO FIX: _pcm16_from_exotel() transcodes Exotel µ-law/MP3 → 16kHz PCM WAV
  - VALIDATION: validate_transcript() checks Unicode range per language
"""

import asyncio, audioop, base64, io, json, logging, os, re, time, wave
from dataclasses import dataclass
from typing import Optional

import httpx

logger = logging.getLogger("cropdoctor.voice")

# ── Config ────────────────────────────────────────────────────────────────────
SARVAM_API_KEY      = os.getenv("SARVAM_API_KEY", "").strip()
SARVAM_STT_URL      = "https://api.sarvam.ai/speech-to-text"

AZURE_SPEECH_KEY    = os.getenv("AZURE_SPEECH_KEY", "").strip()
AZURE_SPEECH_REGION = os.getenv("AZURE_SPEECH_REGION", "centralindia").strip()
AZURE_STT_URL       = ("https://{region}.stt.speech.microsoft.com"
                       "/speech/recognition/conversation/cognitiveservices/v1")

HF_API_TOKEN        = os.getenv("HF_API_TOKEN", "").strip()
HF_WHISPER_URL      = "https://api-inference.huggingface.co/models/openai/whisper-large-v3"

MURF_API_KEY        = os.getenv("MURF_API_KEY", "").strip()
ANTHROPIC_KEY       = os.getenv("ANTHROPIC_API_KEY", "").strip()
MURF_TTS_URL        = "https://api.murf.ai/v1/speech/generate"
CLAUDE_URL          = "https://api.anthropic.com/v1/messages"
HF_GTTS_FALLBACK    = True

STT_CONFIDENCE_THRESHOLD = 0.65
NLU_SKIP_THRESHOLD       = 0.95

VOICE_MAP = {
    "te": {"murf_voice": "te-IN-priya",      "sarvam_lang": "te-IN", "azure_locale": "te-IN", "whisper_lang": "te"},
    "hi": {"murf_voice": "hi-IN-aarav",      "sarvam_lang": "hi-IN", "azure_locale": "hi-IN", "whisper_lang": "hi"},
    "pa": {"murf_voice": "pa-IN-gurpreet",   "sarvam_lang": "pa-IN", "azure_locale": "pa-IN", "whisper_lang": "pa"},
    "mr": {"murf_voice": "mr-IN-aditi",      "sarvam_lang": "mr-IN", "azure_locale": "mr-IN", "whisper_lang": "mr"},
    "en": {"murf_voice": "en-IN-rohan",      "sarvam_lang": "en-IN", "azure_locale": "en-IN", "whisper_lang": "en"},
}

INTENT_KEYWORDS = {
    "water_calc":   ["water","irrigation","నీరు","पानी","ਪਾਣੀ","पाणी","drip","sprinkler"],
    "crop_diag":    ["disease","photo","image","రోగం","बीमारी","ਬਿਮਾਰੀ","रोग","yellow","spot","blight"],
    "market_price": ["price","mandi","rate","ధర","भाव","ਭਾਅ","दर"],
    "weather":      ["weather","rain","forecast","వాతావరణం","मौसम","ਮੌਸਮ"],
}

_UNICODE_RANGES = {
    "te": ('\u0c00', '\u0c7f'),
    "hi": ('\u0900', '\u097f'),
    "mr": ('\u0900', '\u097f'),
    "pa": ('\u0a00', '\u0a7f'),
}

_NLU_SYSTEM = ("Agricultural slot extractor. JSON only. No preamble. "
               "Keys: intent(water_calc|crop_diag|market_price|weather), "
               "crop, acres(float), soil(Black|Red|Sandy|Loamy), "
               "irrigation, district, symptom. null=missing.")
_NLU_PROMPT = "Lang:{lang} Intent:{intent} Utterance:{utterance}\nSlots JSON:"


@dataclass
class STTResult:
    transcript: str; confidence: float; lang: str; duration_ms: int; engine: str

@dataclass
class NLUResult:
    intent: str; slots: dict; missing: list; engine: str; tokens_used: int = 0

@dataclass
class TTSResult:
    audio_bytes: bytes; mime_type: str; engine: str; duration_ms: int


# ═══════════════════════════════════════════════════════════════════
# AUDIO TRANSCODING — V15 core fix
# ═══════════════════════════════════════════════════════════════════
def _pcm16_from_exotel(raw_bytes: bytes, src_content_type: str = "audio/wav") -> bytes:
    """Transcode Exotel telephony audio to 16kHz PCM-16 mono WAV.
    Handles: µ-law WAV (most common), PCM WAV, MP3."""
    ct = (src_content_type or "audio/wav").lower()

    if "mpeg" in ct or "mp3" in ct:
        try:
            from pydub import AudioSegment
            seg = (AudioSegment.from_mp3(io.BytesIO(raw_bytes))
                   .set_frame_rate(16000).set_sample_width(2).set_channels(1))
            buf = io.BytesIO(); seg.export(buf, format="wav"); return buf.getvalue()
        except Exception as exc:
            logger.warning(f"MP3 transcode failed ({exc}), using raw bytes"); return raw_bytes

    try:
        with wave.open(io.BytesIO(raw_bytes)) as wf:
            fmt = wf.getcomptype(); n_ch = wf.getnchannels()
            sw = wf.getsampwidth(); fr = wf.getframerate()
            frames = wf.readframes(wf.getnframes())
        if fmt in ("ULAW", "ulaw"):
            frames = audioop.ulaw2lin(frames, 2); sw = 2
        elif fmt in ("ALAW", "alaw"):
            frames = audioop.alaw2lin(frames, 2); sw = 2
        if n_ch == 2:
            frames = audioop.tomono(frames, sw, 0.5)
        if fr != 16000:
            frames, _ = audioop.ratecv(frames, sw, 1, fr, 16000, None)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as out:
            out.setnchannels(1); out.setsampwidth(2); out.setframerate(16000); out.writeframes(frames)
        return buf.getvalue()
    except Exception as exc:
        logger.warning(f"WAV transcode failed ({exc}), using raw bytes"); return raw_bytes


def validate_transcript(transcript: str, lang: str) -> bool:
    """Check transcript contains chars from expected language Unicode block."""
    if not transcript or len(transcript.strip()) < 2: return False
    if lang == "en": return len(transcript.strip()) >= 3
    rng = _UNICODE_RANGES.get(lang)
    if rng:
        lo, hi = rng
        return any(lo <= ch <= hi for ch in transcript) or any(ch.isdigit() for ch in transcript)
    return len(transcript.strip()) >= 3


# ═══════════════════════════════════════════════════════════════════
# STT — 3-tier pipeline
# ═══════════════════════════════════════════════════════════════════
async def transcribe(audio_bytes: bytes, lang: str = "te",
                     client: Optional[httpx.AsyncClient] = None,
                     src_content_type: str = "audio/wav") -> STTResult:
    t0 = time.monotonic(); cfg = VOICE_MAP.get(lang, VOICE_MAP["en"])
    _client = client or httpx.AsyncClient(timeout=10.0)

    try:
        audio_wav = _pcm16_from_exotel(audio_bytes, src_content_type)
    except Exception as exc:
        logger.warning(f"Transcode error: {exc}"); audio_wav = audio_bytes

    # Tier 1: Sarvam AI
    if SARVAM_API_KEY:
        try:
            resp = await _client.post(SARVAM_STT_URL,
                headers={"api-subscription-key": SARVAM_API_KEY, "Content-Type": "application/json"},
                json={"model": "saarika:v2", "language_code": cfg["sarvam_lang"],
                      "audio": base64.b64encode(audio_wav).decode(), "with_timestamps": False},
                timeout=8.0)
            resp.raise_for_status(); data = resp.json()
            transcript = data.get("transcript", "").strip()
            confidence = float(data.get("confidence", 0.80))
            elapsed = int((time.monotonic() - t0) * 1000)
            if validate_transcript(transcript, lang):
                logger.info(f"Sarvam [{lang}]: '{transcript[:60]}' conf={confidence:.2f} {elapsed}ms")
                if not client: await _client.aclose()
                return STTResult(transcript, confidence, lang, elapsed, "sarvam")
            logger.warning(f"Sarvam validation fail: '{transcript[:40]}' -> Azure fallback")
        except Exception as exc:
            logger.warning(f"Sarvam failed: {exc}")

    # Tier 2: Azure
    if AZURE_SPEECH_KEY:
        try:
            resp = await _client.post(AZURE_STT_URL.format(region=AZURE_SPEECH_REGION),
                params={"language": cfg["azure_locale"], "format": "detailed"},
                headers={"Ocp-Apim-Subscription-Key": AZURE_SPEECH_KEY,
                         "Content-Type": "audio/wav; codecs=audio/pcm; samplerate=16000"},
                content=audio_wav, timeout=8.0)
            resp.raise_for_status(); data = resp.json()
            best = (data.get("NBest") or [{}])[0]
            transcript = best.get("Display", "").strip()
            confidence = float(best.get("Confidence", 0.0))
            elapsed = int((time.monotonic() - t0) * 1000)
            if validate_transcript(transcript, lang):
                logger.info(f"Azure [{lang}]: '{transcript[:60]}' conf={confidence:.2f} {elapsed}ms")
                if not client: await _client.aclose()
                return STTResult(transcript, confidence, lang, elapsed, "azure")
            logger.warning(f"Azure validation fail -> Whisper fallback")
        except Exception as exc:
            logger.warning(f"Azure failed: {exc}")

    # Tier 3: Whisper (V15 fix: explicit language param)
    if HF_API_TOKEN:
        try:
            resp = await _client.post(HF_WHISPER_URL,
                headers={"Authorization": f"Bearer {HF_API_TOKEN}", "Content-Type": "application/json"},
                json={"inputs": base64.b64encode(audio_wav).decode(),
                      "parameters": {"language": cfg["whisper_lang"], "task": "transcribe"}},  # FIX
                timeout=15.0)
            resp.raise_for_status()
            transcript = resp.json().get("text", "").strip()
            elapsed = int((time.monotonic() - t0) * 1000)
            if validate_transcript(transcript, lang):
                logger.info(f"Whisper [{lang}]: '{transcript[:60]}' {elapsed}ms")
                if not client: await _client.aclose()
                return STTResult(transcript, 0.65, lang, elapsed, "whisper")
        except Exception as exc:
            logger.error(f"Whisper failed: {exc}")

    logger.error(f"All STT tiers failed lang={lang}")
    if not client: await _client.aclose()
    return STTResult("", 0.0, lang, 0, "none")


# ═══════════════════════════════════════════════════════════════════
# NLU
# ═══════════════════════════════════════════════════════════════════
def _keyword_intent(text: str) -> Optional[str]:
    lower = text.lower()
    for intent, kws in INTENT_KEYWORDS.items():
        if any(kw in lower for kw in kws): return intent
    return None

def _required_slots(intent: str) -> list:
    return {"water_calc": ["crop","acres","soil"], "crop_diag": ["crop"],
            "market_price": ["crop"], "weather": []}.get(intent, [])

def _extract_basic_slots(text: str, intent: str) -> dict:
    slots = {}
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:acres?|ఎకరాలు|एकड़|ਏਕੜ)", text, re.I)
    if m: slots["acres"] = float(m.group(1))
    for crop in ["wheat","rice","cotton","maize","tomato","potato","onion","వరి","గోధుమ",
                 "పత్తి","बाजरा","गेहूं","groundnut","chilli","bajra","soybean","sugarcane"]:
        if crop.lower() in text.lower(): slots["crop"] = crop; break
    return slots

async def extract_slots(transcript: str, lang: str, current_intent: Optional[str] = None,
                        confidence: float = 0.0, client: Optional[httpx.AsyncClient] = None) -> NLUResult:
    if confidence >= NLU_SKIP_THRESHOLD:
        intent = _keyword_intent(transcript) or current_intent or "unknown"
        if intent != "unknown":
            return NLUResult(intent, _extract_basic_slots(transcript, intent), _required_slots(intent), "keyword")
    if not ANTHROPIC_KEY:
        intent = _keyword_intent(transcript) or current_intent or "unknown"
        return NLUResult(intent, {}, _required_slots(intent), "keyword")
    _client = client or httpx.AsyncClient(timeout=10.0)
    try:
        resp = await _client.post(CLAUDE_URL,
            headers={"x-api-key": ANTHROPIC_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": "claude-haiku-4-5-20251001", "max_tokens": 120, "system": _NLU_SYSTEM,
                  "messages": [{"role": "user", "content": _NLU_PROMPT.format(
                      lang=lang, intent=current_intent or "unknown", utterance=transcript[:300])}]})
        resp.raise_for_status(); data = resp.json()
        raw = re.sub(r"```json|```", "", data["content"][0]["text"]).strip()
        slots_raw = json.loads(raw)
        tokens = data.get("usage", {}).get("input_tokens", 0) + data.get("usage", {}).get("output_tokens", 0)
        intent = slots_raw.pop("intent", current_intent or "unknown")
        slots = {k: v for k, v in slots_raw.items() if v is not None}
        if not client: await _client.aclose()
        return NLUResult(intent, slots, [s for s in _required_slots(intent) if s not in slots], "haiku", tokens)
    except Exception as exc:
        logger.warning(f"Haiku NLU failed: {exc}")
        if not client: await _client.aclose()
        intent = _keyword_intent(transcript) or current_intent or "unknown"
        return NLUResult(intent, {}, _required_slots(intent), "keyword_fallback")


# ═══════════════════════════════════════════════════════════════════
# TTS — unchanged from V14 (working correctly)
# ═══════════════════════════════════════════════════════════════════
async def synthesize(text: str, lang: str = "te", client: Optional[httpx.AsyncClient] = None) -> TTSResult:
    t0 = time.monotonic(); cfg = VOICE_MAP.get(lang, VOICE_MAP["en"])
    _client = client or httpx.AsyncClient(timeout=12.0)
    clean = re.sub(r"<[^>]+>", "", text).strip()
    if MURF_API_KEY:
        try:
            resp = await _client.post(MURF_TTS_URL,
                headers={"api-key": MURF_API_KEY, "Content-Type": "application/json"},
                json={"voiceId": cfg["murf_voice"], "text": clean[:500],
                      "format": "MP3", "sampleRate": 8000, "pitch": 0, "rate": -5})
            resp.raise_for_status(); data = resp.json()
            audio_url = data.get("audioFile") or data.get("encodedAudio")
            if audio_url and audio_url.startswith("http"):
                audio_bytes = (await _client.get(audio_url)).content
            else:
                audio_bytes = base64.b64decode(audio_url or "")
            elapsed = int((time.monotonic() - t0) * 1000)
            if not client: await _client.aclose()
            return TTSResult(audio_bytes, "audio/mp3", "murf", elapsed)
        except Exception as exc:
            logger.warning(f"Murf TTS failed: {exc}")
    if HF_GTTS_FALLBACK:
        try:
            from gtts import gTTS
            buf = io.BytesIO(); gTTS(text=clean[:400], lang=lang if lang in ("te","hi","pa","mr","en") else "en", slow=False).write_to_fp(buf)
            elapsed = int((time.monotonic() - t0) * 1000)
            if not client: await _client.aclose()
            return TTSResult(buf.getvalue(), "audio/mpeg", "gtts", elapsed)
        except Exception as exc:
            logger.error(f"gTTS failed: {exc}")
    if not client: await _client.aclose()
    return TTSResult(b"", "audio/mp3", "none", 0)
