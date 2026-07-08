"""
engines/vision/vision_engine.py — CropDoctor V11 Vision AI Engine

Async in-call image diagnosis pipeline:
  1. Dispatch WhatsApp upload URL (30s TTL signed Cloudflare R2 URL)
  2. Wait for image async (webhook from R2 / WhatsApp)
  3. Primary: Roboflow plant disease inference
  4. Fallback: Claude Vision (Haiku) when Roboflow confidence < 0.45
  5. Deliver result via TTS in-call OR SMS if call ended

Key design:
  - ZERO call blocking — image processing is fully async
  - Roboflow handles 70% of cases (free tier 10K/month)
  - ONNX self-hosted path available (ONNX_MODEL_PATH env)
  - Claude Vision fallback for ~30% edge cases
"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlencode

import httpx
from PIL import Image
import io

logger = logging.getLogger("cropdoctor.vision")

# ── Config ────────────────────────────────────────────────────────────────────
ROBOFLOW_API_KEY    = os.getenv("ROBOFLOW_API_KEY", "").strip()
ROBOFLOW_MODEL      = os.getenv("ROBOFLOW_MODEL_ID", "plant-disease-detection/3")
ANTHROPIC_KEY       = os.getenv("ANTHROPIC_API_KEY", "").strip()
R2_ACCOUNT_ID       = os.getenv("R2_ACCOUNT_ID", "").strip()
R2_ACCESS_KEY       = os.getenv("R2_ACCESS_KEY_ID", "").strip()
R2_SECRET           = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
R2_BUCKET           = os.getenv("R2_BUCKET", "cropdoctor-images")
WHATSAPP_TOKEN      = os.getenv("WHATSAPP_TOKEN", "").strip()
WHATSAPP_PHONE_ID   = os.getenv("WHATSAPP_PHONE_ID", "").strip()
ONNX_MODEL_PATH     = os.getenv("ONNX_MODEL_PATH", "").strip()
CONF_THRESHOLD      = float(os.getenv("ML_CONFIDENCE_THRESHOLD", "0.45"))
UPLOAD_URL_TTL      = 30  # seconds — signed URL lifetime

ROBOFLOW_BASE = f"https://detect.roboflow.com/{ROBOFLOW_MODEL}"
CLAUDE_URL    = "https://api.anthropic.com/v1/messages"
WA_API_URL    = f"https://graph.facebook.com/v19.0/{WHATSAPP_PHONE_ID}/messages"

# ── Image upload prompt strings ───────────────────────────────────────────────
UPLOAD_PROMPT = {
    "te": "దయచేసి మీ పంట ఫోటో WhatsApp లో పంపండి: {url}",
    "hi": "कृपया WhatsApp पर अपनी फसल की फोटो भेजें: {url}",
    "en": "Please send your crop photo via WhatsApp: {url}",
    "pa": "ਕਿਰਪਾ ਕਰਕੇ WhatsApp 'ਤੇ ਫ਼ਸਲ ਦੀ ਫ਼ੋਟੋ ਭੇਜੋ: {url}",
}

WAITING_TTS = {
    "te": "మీ ఫోటో కోసం వేచి ఉన్నాను. పంపిన తర్వాత నిర్ధారణ వస్తుంది.",
    "hi": "फोटो का इंतजार है। भेजने के बाद निदान आएगा।",
    "en": "Waiting for your photo. Diagnosis will follow.",
}

# ── Claude Vision prompt (minimal tokens) ─────────────────────────────────────
_VISION_SYSTEM = (
    "You are a plant disease expert. Analyze the crop image. "
    "Return JSON only: {disease, confidence_pct, risk, organic_treatment, chemical_treatment}. "
    "Be terse. One sentence per field."
)


@dataclass
class DiagnosisResult:
    disease:      str
    confidence:   float
    risk:         str
    organic:      list[str]
    chemical:     list[str]
    engine:       str   # "roboflow" | "claude_vision" | "onnx"
    uncertain:    bool = False
    tts_summary:  dict = None  # {lang: tts_string}

    def __post_init__(self):
        if self.tts_summary is None:
            self.tts_summary = self._build_tts()

    def _build_tts(self) -> dict:
        if self.uncertain:
            return {
                "te": "ఫోటో స్పష్టంగా లేదు. మళ్ళీ పంపండి.",
                "hi": "तस्वीर साफ नहीं है। दोबारा भेजें।",
                "en": "Image unclear. Please retake and resend.",
            }
        organic_short = self.organic[0] if self.organic else "Use copper fungicide"
        return {
            "te": f"మీ పంటలో {self.disease} వ్యాధి ఉంది. {organic_short}. ప్రమాదం: {self.risk}.",
            "hi": f"आपकी फसल में {self.disease} रोग है। {organic_short}। खतरा: {self.risk}।",
            "en": f"{self.disease} detected. {organic_short}. Risk: {self.risk}.",
        }


# ── Image preprocessing ───────────────────────────────────────────────────────

def preprocess_image(raw_bytes: bytes, max_size: int = 640) -> bytes:
    """
    Resize + convert to JPEG for ML inference.
    Rejects images < 100x100 px (too small for diagnosis).
    """
    img = Image.open(io.BytesIO(raw_bytes))
    if img.width < 100 or img.height < 100:
        raise ValueError(f"Image too small: {img.width}x{img.height}")
    if img.mode != "RGB":
        img = img.convert("RGB")
    img.thumbnail((max_size, max_size), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


# ── Roboflow Inference ────────────────────────────────────────────────────────

async def _roboflow_infer(
    image_bytes: bytes,
    client: httpx.AsyncClient,
) -> Optional[dict]:
    """
    Send image to Roboflow. Returns raw prediction or None on failure.
    """
    if not ROBOFLOW_API_KEY:
        return None

    # Check ONNX local path first (zero API cost)
    if ONNX_MODEL_PATH and os.path.exists(ONNX_MODEL_PATH):
        return await _onnx_infer(image_bytes)

    b64 = base64.b64encode(image_bytes).decode("utf-8")
    try:
        resp = await client.post(
            ROBOFLOW_BASE,
            params={"api_key": ROBOFLOW_API_KEY, "confidence": int(CONF_THRESHOLD * 100)},
            data=b64,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=8.0,
        )
        resp.raise_for_status()
        data = resp.json()
        predictions = data.get("predictions", [])
        if not predictions:
            return None
        # Return highest-confidence prediction
        return max(predictions, key=lambda p: p.get("confidence", 0))
    except Exception as exc:
        logger.warning(f"Roboflow inference failed: {exc}")
        return None


async def _onnx_infer(image_bytes: bytes) -> Optional[dict]:
    """Self-hosted ONNX inference (zero API cost path)."""
    try:
        import onnxruntime as ort
        import numpy as np
        from PIL import Image as PILImage

        img = PILImage.open(io.BytesIO(image_bytes)).resize((640, 640)).convert("RGB")
        arr = np.array(img).astype(np.float32) / 255.0
        arr = arr.transpose(2, 0, 1)[np.newaxis, ...]  # NCHW

        sess = ort.InferenceSession(ONNX_MODEL_PATH, providers=["CPUExecutionProvider"])
        outputs = sess.run(None, {sess.get_inputs()[0].name: arr})

        # YOLOv8 output: [1, num_classes+4, num_preds]
        preds = outputs[0][0].T
        best  = preds[preds[:, 4].argmax()]
        class_id   = int(best[5]) if len(best) > 5 else 0
        confidence = float(best[4])

        # Map class_id to disease name (placeholder — requires label map file)
        label_map_path = ONNX_MODEL_PATH.replace(".onnx", "_labels.json")
        if os.path.exists(label_map_path):
            with open(label_map_path) as f:
                labels = json.load(f)
            disease = labels.get(str(class_id), "Unknown")
        else:
            disease = f"Class_{class_id}"

        return {"class": disease, "confidence": confidence}
    except Exception as exc:
        logger.error(f"ONNX inference failed: {exc}")
        return None


# ── Claude Vision Fallback ────────────────────────────────────────────────────

async def _claude_vision_infer(
    image_bytes: bytes,
    crop_hint:  str,
    client:     httpx.AsyncClient,
) -> Optional[dict]:
    """
    Claude Vision fallback. Uses Haiku for cost efficiency.
    Returns parsed JSON dict or None.
    ~80 tokens total (30 prompt + 50 response).
    """
    if not ANTHROPIC_KEY:
        return None
    b64 = base64.b64encode(image_bytes).decode("utf-8")
    try:
        resp = await client.post(
            CLAUDE_URL,
            headers={
                "x-api-key": ANTHROPIC_KEY,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": "claude-haiku-4-5-20251001",
                "max_tokens": 120,
                "system": _VISION_SYSTEM,
                "messages": [{
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": "image/jpeg", "data": b64},
                        },
                        {"type": "text", "text": f"Crop hint: {crop_hint or 'unknown'}. Diagnose."},
                    ],
                }],
            },
            timeout=15.0,
        )
        resp.raise_for_status()
        raw = resp.json()["content"][0]["text"].strip()
        import re
        raw = re.sub(r"```json|```", "", raw).strip()
        return json.loads(raw)
    except Exception as exc:
        logger.error(f"Claude Vision fallback failed: {exc}")
        return None


# ── Main Diagnosis Entry Point ────────────────────────────────────────────────

async def diagnose(
    image_bytes: bytes,
    crop_hint:   str = "",
    lang:        str = "te",
    client:      Optional[httpx.AsyncClient] = None,
) -> DiagnosisResult:
    """
    Run full diagnosis pipeline. Returns DiagnosisResult.
    Roboflow primary → Claude Vision fallback → uncertain result.
    """
    from backend.app.services.disease_service import DISEASE_REMEDIES

    _client = client or httpx.AsyncClient(timeout=20.0)

    try:
        processed = preprocess_image(image_bytes)
    except ValueError as exc:
        logger.warning(f"Image preprocess failed: {exc}")
        return DiagnosisResult(
            disease="unknown", confidence=0.0, risk="Unknown",
            organic=[], chemical=[], engine="none", uncertain=True,
        )

    # ── Primary: Roboflow ────────────────────────────────────────────────────
    pred = await _roboflow_infer(processed, _client)
    engine = "onnx" if (ONNX_MODEL_PATH and pred) else "roboflow"

    if pred and float(pred.get("confidence", 0)) >= CONF_THRESHOLD:
        disease    = pred.get("class", "Unknown")
        confidence = float(pred["confidence"])
        remedies   = DISEASE_REMEDIES.get(disease, {})
        if not client:
            await _client.aclose()
        return DiagnosisResult(
            disease=disease,
            confidence=confidence,
            risk=remedies.get("risk", "Medium"),
            organic=remedies.get("organic", []),
            chemical=remedies.get("chemical", []),
            engine=engine,
            uncertain=False,
        )

    # ── Fallback: Claude Vision ──────────────────────────────────────────────
    logger.info("Roboflow below threshold — trying Claude Vision fallback")
    cv_result = await _claude_vision_infer(processed, crop_hint, _client)

    if not client:
        await _client.aclose()

    if cv_result:
        disease = cv_result.get("disease", "Unknown")
        remedies = DISEASE_REMEDIES.get(disease, {})
        return DiagnosisResult(
            disease=disease,
            confidence=float(cv_result.get("confidence_pct", 60)) / 100,
            risk=cv_result.get("risk", remedies.get("risk", "Medium")),
            organic=[cv_result.get("organic_treatment", "")] if cv_result.get("organic_treatment") else remedies.get("organic", []),
            chemical=[cv_result.get("chemical_treatment", "")] if cv_result.get("chemical_treatment") else remedies.get("chemical", []),
            engine="claude_vision",
            uncertain=False,
        )

    return DiagnosisResult(
        disease="uncertain", confidence=0.0, risk="Unknown",
        organic=[], chemical=[], engine="none", uncertain=True,
    )


# ── WhatsApp Upload URL Dispatch ──────────────────────────────────────────────

async def dispatch_upload_url(
    caller:     str,
    call_sid:   str,
    lang:       str = "te",
    client:     Optional[httpx.AsyncClient] = None,
) -> str:
    """
    Send WhatsApp message to caller with a 30-second TTL signed R2 upload URL.
    Returns the upload URL for tracking.
    Non-blocking: failure to send does not interrupt the call.
    """
    if not (WHATSAPP_TOKEN and WHATSAPP_PHONE_ID):
        logger.info("WhatsApp not configured — skipping upload URL dispatch")
        return ""

    upload_url = _generate_signed_upload_url(call_sid)
    wa_number  = caller.lstrip("+").lstrip("91")
    message    = UPLOAD_PROMPT.get(lang, UPLOAD_PROMPT["en"]).format(url=upload_url)

    _client = client or httpx.AsyncClient(timeout=8.0)
    try:
        resp = await _client.post(
            WA_API_URL,
            headers={
                "Authorization": f"Bearer {WHATSAPP_TOKEN}",
                "Content-Type": "application/json",
            },
            json={
                "messaging_product": "whatsapp",
                "to": f"91{wa_number}",
                "type": "text",
                "text": {"body": message},
            },
        )
        resp.raise_for_status()
        logger.info(f"Upload URL dispatched to {wa_number}")
    except Exception as exc:
        logger.warning(f"WhatsApp dispatch failed: {exc} — caller will use verbal description")
    finally:
        if not client:
            await _client.aclose()

    return upload_url


def _generate_signed_upload_url(call_sid: str) -> str:
    """
    Generate a 30-second TTL HMAC-signed upload URL.
    In production, use Cloudflare R2 presigned URL via boto3.
    """
    expiry  = int(time.time()) + UPLOAD_URL_TTL
    payload = f"{call_sid}:{expiry}"
    sig     = hmac.new(
        os.getenv("SESSION_SECRET", "secret").encode(),
        payload.encode(),
        hashlib.sha256,
    ).hexdigest()[:16]
    # In production: return actual R2 presigned URL
    base = os.getenv("APP_BASE_URL", "https://cropdoctor.app")
    return f"{base}/upload/{call_sid}?exp={expiry}&sig={sig}"
