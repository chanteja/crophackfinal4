"""
engines/voice/tts_cache.py — CropDoctor V15 TTS CDN Cache

NEW FILE — V15

Exotel <Play> requires an HTTPS URL to an MP3 file (NOT inline text).
Previous V14 code passed raw text strings to ExoML <Play> → silent calls.

This module:
  1. Pre-renders all static IVR prompts to CDN URLs at startup
  2. Provides get_tts_url() for on-demand synthesis + caching
  3. Falls back gracefully if storage is unavailable
"""

import hashlib, logging, os, io
from typing import Optional

logger = logging.getLogger("cropdoctor.tts_cache")

STATIC_PROMPTS_TE = {
    "lang_select":     "నమస్కారం! క్రాప్ డాక్టర్ కు స్వాగతం. తెలుగు కోసం ఒకటి నొక్కండి.",
    "menu_main":       "వాటర్ కాలిక్యులేటర్ కోసం ఒకటి. క్రాప్ డయాగ్నాసిస్ కోసం రెండు. మార్కెట్ ధరల కోసం మూడు. వాతావరణ సమాచారం కోసం నాలుగు.",
    "confirm_water":   "వాటర్ కాలిక్యులేషన్ కోసం ఒకటి నొక్కండి. వెనక్కి వెళ్ళడానికి తొమ్మిది.",
    "confirm_diag":    "క్రాప్ డయాగ్నాసిస్ కోసం ఒకటి నొక్కండి. వెనక్కి వెళ్ళడానికి తొమ్మిది.",
    "ask_crop":        "మీ పంట పేరు చెప్పండి లేదా DTMF లో నమోదు చేయండి.",
    "ask_acres":       "మీ పొలం ఎన్ని ఎకరాలు?",
    "ask_soil":        "నేల రకం: నల్ల నేల కోసం ఒకటి, ఎర్ర నేల కోసం రెండు, ఇసుక నేల కోసం మూడు, లోమీ కోసం నాలుగు.",
    "sms_sent":        "మీ ఫోన్ కు SMS పంపబడింది. ధన్యవాదాలు.",
    "goodbye":         "క్రాప్ డాక్టర్ ఉపయోగించినందుకు ధన్యవాదాలు. మీ పంటకు శుభం.",
    "error_retry":     "క్షమించండి, మళ్ళీ ప్రయత్నించండి.",
    "timeout":         "సమయం ముగిసింది. మళ్ళీ నొక్కండి.",
}

STATIC_PROMPTS_HI = {
    "lang_select":     "नमस्कार! क्रॉप डॉक्टर में आपका स्वागत है। हिंदी के लिए दो दबाएं।",
    "menu_main":       "वाटर कैलकुलेटर के लिए एक। क्रॉप डायग्नोसिस के लिए दो। मार्केट भाव के लिए तीन। मौसम जानकारी के लिए चार।",
    "sms_sent":        "आपके फोन पर SMS भेजा गया। धन्यवाद।",
    "goodbye":         "क्रॉप डॉक्टर का उपयोग करने के लिए धन्यवाद।",
    "error_retry":     "माफ करें, कृपया फिर से प्रयास करें।",
}

STATIC_PROMPTS_EN = {
    "lang_select":     "Welcome to Crop Doctor. Press three for English.",
    "menu_main":       "Press one for water calculator. Press two for crop diagnosis. Press three for market prices. Press four for weather.",
    "sms_sent":        "SMS sent to your phone. Thank you.",
    "goodbye":         "Thank you for using Crop Doctor. Goodbye.",
    "error_retry":     "Sorry, please try again.",
}

ALL_STATIC_PROMPTS = {
    "te": STATIC_PROMPTS_TE,
    "hi": STATIC_PROMPTS_HI,
    "en": STATIC_PROMPTS_EN,
}


def _cache_key(text: str, lang: str) -> str:
    return f"tts_url:{hashlib.md5((text + lang).encode()).hexdigest()}"


async def get_tts_url(text: str, lang: str, redis_client=None, storage_client=None) -> Optional[str]:
    """
    Return CDN URL for TTS audio. Checks Redis cache first.
    Falls back to None if storage unavailable (caller uses inline gTTS).
    """
    if not redis_client:
        return None
    try:
        cached = await redis_client.get(_cache_key(text, lang))
        if cached:
            return cached if isinstance(cached, str) else cached.decode()
    except Exception as exc:
        logger.warning(f"Redis cache check failed: {exc}")
        return None

    # On-demand synthesis + upload
    if not storage_client:
        return None
    try:
        from engines.voice.voice_engine import synthesize
        result = await synthesize(text, lang)
        if not result.audio_bytes:
            return None
        key = f"ivr/dynamic/{_cache_key(text, lang)}.mp3"
        url = await storage_client.upload_public(key, result.audio_bytes, "audio/mpeg")
        await redis_client.setex(_cache_key(text, lang), 86400, url)
        logger.info(f"TTS cached: {lang} '{text[:40]}' -> {url}")
        return url
    except Exception as exc:
        logger.warning(f"TTS on-demand synthesis/upload failed: {exc}")
        return None


async def prerender_all_prompts(redis_client, storage_client) -> dict:
    """
    Pre-render all static IVR prompts to CDN at startup.
    Returns dict of {lang:key -> url}.
    """
    results = {}
    for lang, prompts in ALL_STATIC_PROMPTS.items():
        for key, text in prompts.items():
            try:
                cache_k = _cache_key(text, lang)
                existing = await redis_client.get(cache_k)
                if existing:
                    url = existing if isinstance(existing, str) else existing.decode()
                    results[f"{lang}:{key}"] = url
                    logger.debug(f"TTS already cached: {lang}:{key}")
                    continue
                url = await get_tts_url(text, lang, redis_client, storage_client)
                if url:
                    results[f"{lang}:{key}"] = url
                    logger.info(f"Pre-rendered: {lang}:{key}")
            except Exception as exc:
                logger.warning(f"Pre-render failed {lang}:{key}: {exc}")
    logger.info(f"TTS pre-render complete: {len(results)}/{sum(len(v) for v in ALL_STATIC_PROMPTS.values())} prompts cached")
    return results
