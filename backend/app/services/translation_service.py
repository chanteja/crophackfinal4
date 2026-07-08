"""
app/services/translation_service.py — Multilingual support for Indian farmers.

CRITICAL FIX from v3:
  Previous version was a no-op stub: translate() returned the original
  English text regardless of target_lang. Multilingual support —
  the product's primary differentiator for rural India — was non-functional.

This version:
  - Uses IndicTrans2 via Hugging Face Inference API (free tier)
  - Caches translations in Redis (same text + lang → same result)
  - Falls back to English gracefully if HF API unavailable
  - Supports: Hindi (hi), Marathi (mr), Telugu (te), Punjabi (pa)

Phase 2: Deploy IndicTrans2 on Hugging Face Spaces (free GPU) and
point HF_API_URL to your own endpoint. Zero change to this file.
"""

import hashlib
import json
import logging

import httpx

from backend.app.core.config import settings

logger = logging.getLogger(__name__)

# IndicTrans2 BCP-47 language codes
LANG_CODE_MAP = {
    "hi": "hin_Deva",   # Hindi (Devanagari)
    "mr": "mar_Deva",   # Marathi (Devanagari)
    "te": "tel_Telu",   # Telugu
    "pa": "pan_Guru",   # Punjabi (Gurmukhi)
    "kn": "kan_Knda",   # Kannada
    "ta": "tam_Taml",   # Tamil
    "gu": "guj_Gujr",   # Gujarati
    "bn": "ben_Beng",   # Bengali
}

# HuggingFace Inference API endpoint for IndicTrans2
HF_MODEL_URL = "https://api-inference.huggingface.co/models/ai4bharat/indictrans2-en-indic-1B"

# Max chars to translate per call (HF free tier limit)
MAX_TRANSLATE_CHARS = 1000

# Translation cache TTL: 24 hours (translations are deterministic)
CACHE_TTL = 86400


async def translate(text: str, target_lang: str) -> str:
    """
    Translate English text to an Indian regional language.

    Falls back to English if:
    - target_lang is 'en'
    - HF_API_TOKEN is not set
    - HF API is unavailable or rate-limited
    - Text exceeds MAX_TRANSLATE_CHARS (split not yet implemented)

    WHY we translate the full message (not key phrases):
    Rural Indian farmers reading partial English + partial Hindi are
    more confused than reading pure English. All-or-nothing translation.
    """
    if target_lang == "en" or target_lang not in LANG_CODE_MAP:
        return text

    if not settings.HF_API_TOKEN:
        logger.debug(f"HF_API_TOKEN not set — returning English text (target: {target_lang})")
        return text

    # Truncate to avoid HF rate limit on free tier
    if len(text) > MAX_TRANSLATE_CHARS:
        logger.debug(f"Text too long ({len(text)} chars) for translation — returning English")
        return text

    tgt_code = LANG_CODE_MAP[target_lang]

    # Redis cache check
    cache_key = f"trans:{target_lang}:{hashlib.md5(text.encode()).hexdigest()}"
    try:
        from backend.app.core.database import redis_client
        if redis_client:
            cached = await redis_client.get(cache_key)
            if cached:
                return cached  # decode_responses=True — already a str
    except Exception:
        pass

    # Call IndicTrans2 via HuggingFace Inference API
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                HF_MODEL_URL,
                headers={"Authorization": f"Bearer {settings.HF_API_TOKEN}"},
                json={
                    "inputs": text,
                    "parameters": {
                        "src_lang": "eng_Latn",
                        "tgt_lang": tgt_code,
                    },
                },
            )

            if resp.status_code == 503:
                # Model loading — HuggingFace cold start, retry once
                import asyncio
                await asyncio.sleep(3)
                resp = await client.post(
                    HF_MODEL_URL,
                    headers={"Authorization": f"Bearer {settings.HF_API_TOKEN}"},
                    json={"inputs": text, "parameters": {"src_lang": "eng_Latn", "tgt_lang": tgt_code}},
                )

            resp.raise_for_status()
            result = resp.json()

        translated = result[0].get("translation_text", text) if isinstance(result, list) else text

        # Cache the result
        try:
            from backend.app.core.database import redis_client
            if redis_client:
                await redis_client.setex(cache_key, CACHE_TTL, translated)
        except Exception:
            pass

        return translated

    except Exception as e:
        logger.warning(f"IndicTrans2 translation failed (lang={target_lang}): {e} — using English")
        return text
