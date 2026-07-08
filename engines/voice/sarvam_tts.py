"""
engines/voice/sarvam_tts.py — Sarvam bulbul:v1 TTS
Drop-in replacement for Azure TTS in streaming_callbot.py
"""
import os, httpx, logging
from typing import Optional

logger = logging.getLogger("cropdoctor.sarvam_tts")

SARVAM_API_KEY  = os.getenv("SARVAM_API_KEY", "")
SARVAM_TTS_URL  = "https://api.sarvam.ai/text-to-speech"

# bulbul:v1 voice IDs per language
_VOICE = {
    "te": {"target_language_code": "te-IN", "speaker": "chithra"},
    "hi": {"target_language_code": "hi-IN", "speaker": "ananya"},
    "pa": {"target_language_code": "pa-IN", "speaker": "gurpreet"},
    "mr": {"target_language_code": "mr-IN", "speaker": "asha"},
    "en": {"target_language_code": "en-IN", "speaker": "meera"},
}


async def synthesize_sarvam(
    text: str,
    lang: str,
    model: str = "bulbul:v1",
    client: Optional[httpx.AsyncClient] = None,
) -> bytes:
    """Synthesize text to PCM audio bytes via Sarvam bulbul:v1.
    Returns μ-law 8kHz bytes ready for Twilio Media Streams.
    Falls back to empty bytes on error (caller uses Exotel <Say>).
    """
    if not SARVAM_API_KEY:
        return b""

    voice  = _VOICE.get(lang, _VOICE["en"])
    # Sarvam rejects pipe chars — strip pause markers
    clean  = text.replace("|", "").replace("  ", " ").strip()
    # Sarvam max 500 chars per request — chunk if needed
    if len(clean) > 490:
        clean = clean[:490] + "…"

    _close_client = client is None
    _c = client or httpx.AsyncClient(timeout=8.0)
    try:
        resp = await _c.post(
            SARVAM_TTS_URL,
            headers={
                "api-subscription-key": SARVAM_API_KEY,
                "Content-Type": "application/json",
            },
            json={
                "inputs":               [clean],
                "target_language_code": voice["target_language_code"],
                "speaker":              voice["speaker"],
                "pitch":                0,
                "pace":                 1.1,  # slight speed-up for phone calls
                "loudness":             1.5,
                "speech_sample_rate":   8000,  # Twilio telephony rate
                "enable_preprocessing": True,
                "model":                model,
            },
        )
        resp.raise_for_status()
        data = resp.json()
        import base64, audioop, io, wave
        wav_b64 = data["audios"][0]
        wav_bytes = base64.b64decode(wav_b64)
        # Convert WAV → μ-law 8kHz for Twilio
        with wave.open(io.BytesIO(wav_bytes)) as wf:
            pcm = wf.readframes(wf.getnframes())
        ulaw = audioop.lin2ulaw(pcm, 2)
        return ulaw
    except Exception as exc:
        logger.warning(f"Sarvam TTS failed ({lang}): {exc}")
        return b""
    finally:
        if _close_client:
            await _c.aclose()
