"""
infra/onnx/server.py — FastAPI wrapper for ONNX inference service
Exposes a simple HTTP API consumed by the main backend.
"""
from __future__ import annotations
import asyncio, base64, logging, time
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("onnx.server")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Download model on startup if needed
    from engines.vision.onnx_engine import ensure_model
    await ensure_model()
    yield

app = FastAPI(title="CropDoctor ONNX Inference", version="18.0.0", lifespan=lifespan)

class InferenceRequest(BaseModel):
    image_b64: str       # base64-encoded image bytes
    call_sid: str = ""

@app.get("/health")
async def health():
    from engines.vision.onnx_engine import _get_session
    sess = _get_session()
    return {"status": "ok" if sess else "degraded", "model": "plantvillage_efficientnet"}

@app.post("/detect")
async def detect(req: InferenceRequest):
    try:
        image_bytes = base64.b64decode(req.image_b64)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid base64 image")
    try:
        from engines.vision.onnx_engine import detect_disease
        t0 = time.monotonic()
        result = await detect_disease(image_bytes, call_sid=req.call_sid)
        ms = int((time.monotonic() - t0) * 1000)
        return {
            "disease_key": result.disease_key,
            "common_name": result.common_name,
            "confidence": round(result.confidence, 3),
            "risk": result.risk,
            "organic_treatment": result.organic_treatment,
            "chemical_treatment": result.chemical_treatment,
            "prevention": result.prevention,
            "inference_ms": ms,
            "model_used": result.model_used,
        }
    except Exception as exc:
        logger.error(f"Inference failed: {exc}")
        raise HTTPException(status_code=500, detail=str(exc))

@app.get("/metrics")
async def metrics():
    """Prometheus-compatible metrics endpoint."""
    from engines.vision.onnx_engine import _get_session
    sess = _get_session()
    return JSONResponse(content={
        "onnx_model_loaded": 1 if sess else 0,
    })
