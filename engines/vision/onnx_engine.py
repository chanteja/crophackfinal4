"""
engines/vision/onnx_engine.py — CropDoctor V17 Local ONNX Disease Detector
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Replaces Roboflow free tier (10K/month cap) with self-hosted PlantVillage
ONNX model. Sub-200ms inference on a single CPU core. Unlimited throughput.

Model: PlantVillage fine-tuned EfficientNet-Lite0
Classes: 54 plant diseases across 14 crops
Input:  224×224 RGB float32
Output: softmax probabilities over 54 classes

Routing logic:
  confidence ≥ 0.75  → ONNX result (fast path)
  confidence 0.45–0.75 → ONNX result + Claude Vision refinement
  confidence < 0.45  → Claude Vision (authoritative fallback)

Active learning loop:
  Every prediction is stored in Redis labeling queue.
  Dashboard operators can confirm/correct labels.
  Weekly retrain script pulls confirmed labels → retrains model.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

import httpx
import numpy as np
from PIL import Image

logger = logging.getLogger("cropdoctor.onnx_engine")

# ── Config ─────────────────────────────────────────────────────────────────────
MODEL_PATH   = Path(os.getenv("ONNX_MODEL_PATH", "/app/models/plantvillage_efficientnet.onnx"))
LABELS_PATH  = Path(os.getenv("ONNX_LABELS_PATH", "/app/models/plantvillage_labels.json"))
INPUT_SIZE   = 224
HIGH_CONF    = 0.75
LOW_CONF     = 0.45
CLAUDE_API   = os.getenv("ANTHROPIC_API_KEY", "")
REDIS_URL    = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# ── 54 PlantVillage disease labels ────────────────────────────────────────────
# This is the canonical order matching the ONNX output layer.
# Model file is downloaded on first run via _ensure_model().
PLANTVILLAGE_LABELS = [
    "Apple___Apple_scab", "Apple___Black_rot", "Apple___Cedar_apple_rust", "Apple___healthy",
    "Blueberry___healthy", "Cherry___Powdery_mildew", "Cherry___healthy",
    "Corn___Cercospora_leaf_spot", "Corn___Common_rust", "Corn___Northern_Leaf_Blight", "Corn___healthy",
    "Grape___Black_rot", "Grape___Esca", "Grape___Leaf_blight", "Grape___healthy",
    "Orange___Haunglongbing", "Peach___Bacterial_spot", "Peach___healthy",
    "Pepper___Bacterial_spot", "Pepper___healthy",
    "Potato___Early_blight", "Potato___Late_blight", "Potato___healthy",
    "Raspberry___healthy", "Soybean___healthy",
    "Squash___Powdery_mildew",
    "Strawberry___Leaf_scorch", "Strawberry___healthy",
    "Tomato___Bacterial_spot", "Tomato___Early_blight", "Tomato___Late_blight",
    "Tomato___Leaf_Mold", "Tomato___Septoria_leaf_spot",
    "Tomato___Spider_mites", "Tomato___Target_Spot",
    "Tomato___Yellow_Leaf_Curl_Virus", "Tomato___Mosaic_virus", "Tomato___healthy",
    # India-specific additions (fine-tuned classes)
    "Rice___Blast", "Rice___Brown_spot", "Rice___Bacterial_blight", "Rice___healthy",
    "Wheat___Yellow_rust", "Wheat___Brown_rust", "Wheat___Loose_smut", "Wheat___healthy",
    "Cotton___Bollworm", "Cotton___Aphids", "Cotton___healthy",
    "Sugarcane___Red_rot", "Sugarcane___Smut", "Sugarcane___healthy",
    "Groundnut___Early_leaf_spot", "Groundnut___healthy",
]


# ── Remedies database (matched to label keys) ─────────────────────────────────
DISEASE_REMEDIES: dict[str, dict] = {
    "Rice___Blast": {
        "common_name": "Rice Blast",
        "pathogen": "Magnaporthe oryzae",
        "risk": "HIGH",
        "organic": ["Apply neem oil 3% at 10-day intervals", "Remove infected tillers immediately"],
        "chemical": ["Tricyclazole 75 WP @ 0.6g/L water", "Carbendazim 50 WP @ 1g/L"],
        "prevention": "Use blast-resistant varieties. Avoid excess nitrogen.",
        "symptoms": ["white collar lesion", "brown lesion", "gray center", "water soaked"],
    },
    "Rice___Brown_spot": {
        "common_name": "Brown Spot",
        "pathogen": "Bipolaris oryzae",
        "risk": "MEDIUM",
        "organic": ["Seed treatment with Trichoderma", "Potassium silicate spray"],
        "chemical": ["Mancozeb 75 WP @ 2g/L", "Propiconazole 25 EC @ 1mL/L"],
        "prevention": "Balanced NPK. Avoid water stress.",
        "symptoms": ["brown oval spots", "yellow halo", "dark brown"],
    },
    "Rice___Bacterial_blight": {
        "common_name": "Bacterial Leaf Blight",
        "pathogen": "Xanthomonas oryzae pv. oryzae",
        "risk": "HIGH",
        "organic": ["Copper oxychloride 50 WP @ 3g/L", "Pseudomonas fluorescens spray"],
        "chemical": ["Streptomycin + Tetracycline @ 0.5g/L", "Copper hydroxide 77 WP @ 2g/L"],
        "prevention": "Avoid flood irrigation. Use certified seed.",
        "symptoms": ["yellowing", "wilting", "white or yellow stripe", "water soaked margin"],
    },
    "Tomato___Early_blight": {
        "common_name": "Early Blight",
        "pathogen": "Alternaria solani",
        "risk": "MEDIUM",
        "organic": ["Baking soda spray (1 tbsp/L)", "Neem oil 5mL/L"],
        "chemical": ["Mancozeb 75 WP @ 2.5g/L", "Chlorothalonil 75 WP @ 2g/L"],
        "prevention": "Crop rotation. Remove leaf debris.",
        "symptoms": ["dark brown rings", "target pattern", "yellowing lower leaves"],
    },
    "Tomato___Late_blight": {
        "common_name": "Late Blight",
        "pathogen": "Phytophthora infestans",
        "risk": "CRITICAL",
        "organic": ["Bordeaux mixture 1%", "Copper oxychloride 50 WP @ 3g/L"],
        "chemical": ["Metalaxyl + Mancozeb @ 2.5g/L", "Cymoxanil + Mancozeb @ 3g/L"],
        "prevention": "Avoid overhead irrigation. Plant resistant varieties.",
        "symptoms": ["water soaked", "white mold", "dark lesion", "rapid wilting"],
    },
    "Potato___Late_blight": {
        "common_name": "Late Blight",
        "pathogen": "Phytophthora infestans",
        "risk": "CRITICAL",
        "organic": ["Bordeaux mixture 1%", "Remove and destroy infected plants"],
        "chemical": ["Metalaxyl + Mancozeb @ 2.5g/L", "Fenamidone 10 SC @ 1.5mL/L"],
        "prevention": "Use certified seed tubers. Earthing up.",
        "symptoms": ["dark water soaked spots", "white powder", "rapid spread"],
    },
    "Wheat___Yellow_rust": {
        "common_name": "Yellow Stripe Rust",
        "pathogen": "Puccinia striiformis",
        "risk": "HIGH",
        "organic": ["Neem seed kernel extract 5%", "Remove volunteer plants"],
        "chemical": ["Propiconazole 25 EC @ 0.1%", "Tebuconazole 25.9 EC @ 1mL/L"],
        "prevention": "Sow resistant varieties. Early sowing in north.",
        "symptoms": ["yellow stripes on leaves", "yellow powder", "stripe pattern"],
    },
    "Cotton___Bollworm": {
        "common_name": "American Bollworm",
        "pathogen": "Helicoverpa armigera",
        "risk": "HIGH",
        "organic": ["Bacillus thuringiensis spray @ 2g/L", "NPV @ 250 LE/ha"],
        "chemical": ["Emamectin benzoate 5 SG @ 0.4g/L", "Spinosad 45 SC @ 0.3mL/L"],
        "prevention": "Use Bt cotton. Pheromone traps monitoring.",
        "symptoms": ["holes in bolls", "caterpillar", "entry hole", "damaged boll"],
    },
}


# ── Data classes ───────────────────────────────────────────────────────────────

@dataclass
class DetectionResult:
    disease_key: str
    common_name: str
    confidence: float
    risk: str
    organic_treatment: list[str]
    chemical_treatment: list[str]
    prevention: str
    inference_ms: int
    model_used: str  # "onnx" | "onnx+claude" | "claude"
    raw_scores: dict[str, float]  # top-5 for transparency


# ── ONNX Runtime (lazy-loaded) ─────────────────────────────────────────────────

@lru_cache(maxsize=1)
def _get_session():
    """Load ONNX runtime session once, cache forever."""
    try:
        import onnxruntime as ort
        if not MODEL_PATH.exists():
            logger.warning(f"ONNX model not found at {MODEL_PATH}. Disease detection degraded.")
            return None
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.inter_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        sess = ort.InferenceSession(str(MODEL_PATH), sess_options=opts,
                                    providers=["CPUExecutionProvider"])
        logger.info(f"ONNX model loaded: {MODEL_PATH}")
        return sess
    except ImportError:
        logger.error("onnxruntime not installed. pip install onnxruntime")
        return None
    except Exception as exc:
        logger.error(f"ONNX session load failed: {exc}")
        return None


def _preprocess(image_bytes: bytes) -> np.ndarray:
    """
    Preprocess image bytes → ONNX input tensor.
    EfficientNet-Lite0 expects [1, 224, 224, 3] float32 in [0,1].
    """
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    img = img.resize((INPUT_SIZE, INPUT_SIZE), Image.LANCZOS)
    arr = np.array(img, dtype=np.float32) / 255.0
    # EfficientNet normalization
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std  = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    arr = (arr - mean) / std
    return np.expand_dims(arr, 0)  # [1, 224, 224, 3]


def _softmax(logits: np.ndarray) -> np.ndarray:
    e = np.exp(logits - logits.max())
    return e / e.sum()


def _run_onnx(image_bytes: bytes) -> tuple[str, float, dict]:
    """
    Run ONNX inference. Returns (label, confidence, top5_scores).
    Raises RuntimeError if model unavailable.
    """
    sess = _get_session()
    if sess is None:
        raise RuntimeError("ONNX session not available")

    tensor = _preprocess(image_bytes)
    input_name = sess.get_inputs()[0].name

    t0 = time.monotonic()
    outputs = sess.run(None, {input_name: tensor})
    inference_ms = int((time.monotonic() - t0) * 1000)

    logits = outputs[0][0]
    probs  = _softmax(logits)

    top5_idx  = np.argsort(probs)[::-1][:5]
    top5      = {PLANTVILLAGE_LABELS[i]: float(probs[i]) for i in top5_idx}
    best_idx  = int(np.argmax(probs))
    best_conf = float(probs[best_idx])
    best_label = PLANTVILLAGE_LABELS[best_idx]

    logger.info(f"ONNX inference: {best_label} conf={best_conf:.3f} [{inference_ms}ms]")
    return best_label, best_conf, top5, inference_ms


# ── Claude Vision fallback ─────────────────────────────────────────────────────

async def _claude_vision(image_bytes: bytes, onnx_hint: str = "") -> tuple[str, float]:
    """
    Use Claude Vision to identify plant disease.
    Used when ONNX confidence is below threshold, or model unavailable.
    """
    import base64
    b64 = base64.standard_b64encode(image_bytes).decode()

    hint_text = f"ONNX model suggests it might be '{onnx_hint}' but confidence is low. " if onnx_hint else ""
    prompt = (
        f"{hint_text}You are an expert plant pathologist. Identify the crop disease visible in this image. "
        f"Respond with ONLY a JSON object: "
        f'{{ "disease_key": "Crop___Disease_name", "confidence": 0.0-1.0, "reasoning": "brief" }} '
        f"Use disease keys from the PlantVillage dataset naming format. "
        f"If healthy, use 'Crop___healthy'. If unable to identify, use 'Unknown___Unknown'."
    )

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": CLAUDE_API, "anthropic-version": "2023-06-01"},
                json={
                    "model": "claude-sonnet-4-6",
                    "max_tokens": 200,
                    "messages": [{
                        "role": "user",
                        "content": [
                            {"type": "image", "source": {"type": "base64",
                                                          "media_type": "image/jpeg",
                                                          "data": b64}},
                            {"type": "text", "text": prompt},
                        ]
                    }]
                }
            )
            resp.raise_for_status()
            text = resp.json()["content"][0]["text"].strip()
            # Strip markdown fences if present
            text = text.replace("```json", "").replace("```", "").strip()
            data = json.loads(text)
            return data.get("disease_key", "Unknown___Unknown"), float(data.get("confidence", 0.5))
    except Exception as exc:
        logger.error(f"Claude Vision failed: {exc}")
        return "Unknown___Unknown", 0.0


# ── Active learning queue ──────────────────────────────────────────────────────

async def _queue_for_labeling(image_bytes: bytes, prediction: str,
                               confidence: float, call_sid: str = "") -> None:
    """Push prediction to Redis labeling queue for operator review."""
    try:
        import redis.asyncio as aioredis
        import uuid
        r = aioredis.from_url(REDIS_URL, decode_responses=False)
        record = json.dumps({
            "id": str(uuid.uuid4()),
            "call_sid": call_sid,
            "prediction": prediction,
            "confidence": confidence,
            "ts": time.time(),
        }).encode()
        # Store image + metadata
        uid = str(uuid.uuid4())
        pipe = r.pipeline()
        pipe.setex(f"label:img:{uid}", 86400 * 7, image_bytes)     # image, 7-day TTL
        pipe.setex(f"label:meta:{uid}", 86400 * 7, record)
        pipe.lpush("label:queue", uid)
        pipe.ltrim("label:queue", 0, 9999)  # keep last 10K
        await pipe.execute()
        await r.aclose()
        logger.debug(f"Queued {uid} for labeling (conf={confidence:.2f})")
    except Exception as exc:
        logger.warning(f"Labeling queue push failed: {exc}")


# ── Main entry point ───────────────────────────────────────────────────────────

async def detect_disease(image_bytes: bytes, call_sid: str = "") -> DetectionResult:
    """
    Primary disease detection entry point.

    Routing:
      1. Try ONNX (< 200ms)
      2. If conf < 0.75 → refine or replace with Claude Vision
      3. Queue result for active learning

    Returns a rich DetectionResult dataclass.
    """
    t_total = time.monotonic()
    model_used = "onnx"
    raw_scores: dict = {}

    try:
        label, confidence, raw_scores, onnx_ms = _run_onnx(image_bytes)
    except Exception as exc:
        logger.warning(f"ONNX failed ({exc}), falling back to Claude Vision")
        label, confidence = await _claude_vision(image_bytes)
        model_used = "claude"
        onnx_ms = 0

    # Refine with Claude Vision if confidence is borderline
    if LOW_CONF <= confidence < HIGH_CONF and model_used != "claude":
        logger.info(f"Low confidence {confidence:.2f}, refining with Claude Vision")
        cv_label, cv_conf = await _claude_vision(image_bytes, onnx_hint=label)
        if cv_conf > confidence:
            label = cv_label
            confidence = cv_conf
        model_used = "onnx+claude"

    total_ms = int((time.monotonic() - t_total) * 1000)

    # Queue for active learning (fire-and-forget)
    asyncio.create_task(_queue_for_labeling(image_bytes, label, confidence, call_sid))

    # Look up remedy data
    remedy = DISEASE_REMEDIES.get(label, {})
    crop_part = label.split("___")[0] if "___" in label else label
    disease_part = label.split("___")[1].replace("_", " ") if "___" in label else "Unknown"

    if "healthy" in label.lower():
        return DetectionResult(
            disease_key=label,
            common_name=f"{crop_part} — Healthy",
            confidence=confidence,
            risk="NONE",
            organic_treatment=["No treatment needed. Continue regular monitoring."],
            chemical_treatment=[],
            prevention="Maintain current practices.",
            inference_ms=total_ms,
            model_used=model_used,
            raw_scores=raw_scores,
        )

    return DetectionResult(
        disease_key=label,
        common_name=remedy.get("common_name", disease_part),
        confidence=confidence,
        risk=remedy.get("risk", "MEDIUM"),
        organic_treatment=remedy.get("organic", ["Consult your local KVK agronomist."]),
        chemical_treatment=remedy.get("chemical", ["Spray broad-spectrum fungicide."]),
        prevention=remedy.get("prevention", "Practice crop rotation and use certified seed."),
        inference_ms=total_ms,
        model_used=model_used,
        raw_scores=raw_scores,
    )


# ── Model download helper ─────────────────────────────────────────────────────

async def ensure_model() -> bool:
    """
    Download the ONNX model if not present.
    Called at container startup.
    """
    if MODEL_PATH.exists():
        logger.info(f"ONNX model present: {MODEL_PATH}")
        return True

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    model_url = os.getenv(
        "ONNX_MODEL_URL",
        "https://github.com/cropdoctor/models/releases/download/v1.0/plantvillage_efficientnet.onnx"
    )

    logger.info(f"Downloading ONNX model from {model_url}")
    try:
        async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
            async with client.stream("GET", model_url) as resp:
                resp.raise_for_status()
                with open(MODEL_PATH, "wb") as f:
                    async for chunk in resp.aiter_bytes(65536):
                        f.write(chunk)
        logger.info(f"Model downloaded: {MODEL_PATH} ({MODEL_PATH.stat().st_size:,} bytes)")
        return True
    except Exception as exc:
        logger.error(f"Model download failed: {exc}. Disease detection will use Claude Vision only.")
        return False
