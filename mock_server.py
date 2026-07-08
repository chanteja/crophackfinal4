"""
mock_server.py — CropDoctor V32 Demo Server
Serves dashboard.html + mock API endpoints + WebSocket live events.
Run: python mock_server.py
"""
import asyncio, json, random, string, time, uuid
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, FileResponse
from typing import Optional

app = FastAPI(title="CropDoctor V32 Demo", version="32.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

BASE = Path(__file__).parent

# ── Realistic Indian agricultural data ────────────────────────────────────────
DISTRICTS = [
    ("Karimnagar", "Telangana", "te"), ("Warangal", "Telangana", "te"),
    ("Guntur", "Andhra Pradesh", "te"), ("Krishna", "Andhra Pradesh", "te"),
    ("Ludhiana", "Punjab", "pa"), ("Amritsar", "Punjab", "pa"),
    ("Pune", "Maharashtra", "mr"), ("Nashik", "Maharashtra", "mr"),
    ("Thanjavur", "Tamil Nadu", "ta"), ("Raichur", "Karnataka", "kn"),
    ("Varanasi", "Uttar Pradesh", "hi"), ("Lucknow", "Uttar Pradesh", "hi"),
]
CROPS = ["Rice", "Wheat", "Cotton", "Tomato", "Sugarcane", "Maize", "Groundnut", "Chilli"]
DISEASES = [
    ("Rice", "Blast", "HIGH"), ("Rice", "Brown Spot", "MEDIUM"),
    ("Rice", "Leaf Scald", "LOW"), ("Wheat", "Yellow Rust", "HIGH"),
    ("Wheat", "Powdery Mildew", "MEDIUM"), ("Cotton", "Bollworm", "CRITICAL"),
    ("Cotton", "Leaf Curl Virus", "HIGH"), ("Tomato", "Early Blight", "HIGH"),
    ("Tomato", "Late Blight", "CRITICAL"), ("Tomato", "Leaf Mold", "MEDIUM"),
    ("Maize", "Fall Armyworm", "CRITICAL"), ("Groundnut", "Tikka Disease", "MEDIUM"),
    ("Chilli", "Anthracnose", "HIGH"), ("Sugarcane", "Red Rot", "HIGH"),
]
INTENTS = ["watr", "diag", "mrkt", "wthr"]
PHONES = [f"+919{random.randint(100000000,999999999)}" for _ in range(50)]

AGENTS = [
    {"name": "WeatherAgent", "icon": "🌤️", "domain": "Meteorology & Climate"},
    {"name": "WaterAgent", "icon": "💧", "domain": "Irrigation & Hydrology"},
    {"name": "DiseaseAgent", "icon": "🦠", "domain": "Phytopathology & Vision AI"},
    {"name": "MarketAgent", "icon": "📈", "domain": "Commodity Markets & APMC"},
    {"name": "FinanceAgent", "icon": "💰", "domain": "Farm Economics & Credit"},
    {"name": "RiskAgent", "icon": "⚠️", "domain": "Risk Assessment & Insurance"},
    {"name": "SchemeAgent", "icon": "🏛️", "domain": "Government Schemes & Subsidies"},
    {"name": "KnowledgeAgent", "icon": "📚", "domain": "Agricultural Knowledge Base"},
    {"name": "PlanningAgent", "icon": "📋", "domain": "Action Planning & Scheduling"},
]

ws_clients: list[WebSocket] = []

# ── Static file serving ──────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def serve_dashboard():
    return (BASE / "dashboard.html").read_text(encoding="utf-8")

@app.get("/health")
async def health():
    return {"status": "ok", "version": "32.0.0", "agents_active": 9,
            "channels": ["pstn", "whatsapp", "telegram"],
            "uptime_hours": round(random.uniform(120, 720), 1)}

# ── Dashboard Overview ───────────────────────────────────────────────────────
@app.get("/api/v1/dashboard/overview")
async def dashboard_overview():
    return {
        "calls_today": random.randint(2600, 3200),
        "avg_latency_ms": random.randint(680, 790),
        "detections_today": random.randint(1100, 1400),
        "hotspots": [
            {"district": "Karimnagar, Telangana", "disease": "Rice Blast", "cases": random.randint(40, 55), "risk": "CRITICAL", "trend": "up"},
            {"district": "Ludhiana, Punjab", "disease": "Wheat Yellow Rust", "cases": random.randint(25, 38), "risk": "HIGH", "trend": "up"},
            {"district": "Guntur, Andhra Pradesh", "disease": "Cotton Bollworm", "cases": random.randint(20, 32), "risk": "HIGH", "trend": "stable"},
            {"district": "Thanjavur, Tamil Nadu", "disease": "Rice Brown Spot", "cases": random.randint(14, 22), "risk": "MEDIUM", "trend": "down"},
            {"district": "Raichur, Karnataka", "disease": "Tomato Early Blight", "cases": random.randint(10, 18), "risk": "MEDIUM", "trend": "up"},
        ],
        "onnx_distribution": [
            {"label": "Rice Blast", "confidence": 0.94, "count": random.randint(180, 260)},
            {"label": "Tomato Early Blight", "confidence": 0.91, "count": random.randint(140, 200)},
            {"label": "Cotton Bollworm", "confidence": 0.88, "count": random.randint(100, 160)},
            {"label": "Wheat Yellow Rust", "confidence": 0.86, "count": random.randint(80, 130)},
            {"label": "Healthy", "confidence": 0.97, "count": random.randint(300, 450)},
        ],
        "b2b_customers": [
            {"name": "Bayer CropScience", "tier": "ENTERPRISE", "calls": random.randint(12000, 18000), "revenue": "₹5L/mo"},
            {"name": "IFFCO-Tokio Insurance", "tier": "PRO", "calls": random.randint(6000, 9000), "revenue": "₹2L/mo"},
            {"name": "BigBasket Agri", "tier": "STARTER", "calls": random.randint(2000, 4000), "revenue": "₹50K/mo"},
        ],
    }

# ── Simulate call ────────────────────────────────────────────────────────────
@app.post("/api/v1/dashboard/simulate")
async def simulate_call():
    sid = f"sim_{uuid.uuid4().hex[:8]}"
    asyncio.create_task(_run_simulated_call(sid))
    return {"status": "started", "session_id": sid}

async def _broadcast(msg: dict):
    dead = []
    for ws in ws_clients:
        try:
            await ws.send_json(msg)
        except Exception:
            dead.append(ws)
    for d in dead:
        ws_clients.remove(d)

async def _run_simulated_call(sid: str):
    dist = random.choice(DISTRICTS)
    phone = random.choice(PHONES)
    crop, disease, risk = random.choice(DISEASES)
    lang = dist[2]
    intent = random.choice(INTENTS)

    await _broadcast({"event_type": "SESSION_STARTED", "session_id": sid,
                       "farmer_id": phone, "lang": lang, "intent": None,
                       "payload": {"district": dist[0], "state": dist[1]}})
    await asyncio.sleep(random.uniform(1.5, 2.5))

    await _broadcast({"event_type": "LANG_SELECTED", "session_id": sid,
                       "farmer_id": phone, "lang": lang, "intent": None, "payload": {}})
    await asyncio.sleep(random.uniform(1.0, 2.0))

    await _broadcast({"event_type": "INTENT_CONFIRMED", "session_id": sid,
                       "farmer_id": phone, "lang": lang, "intent": intent, "payload": {}})
    await asyncio.sleep(random.uniform(2.0, 3.5))

    if intent == "diag":
        conf = round(random.uniform(0.78, 0.98), 2)
        await _broadcast({"event_type": "DISEASE_DETECTED", "session_id": sid,
                           "farmer_id": phone, "lang": lang, "intent": intent,
                           "payload": {"crop": crop, "disease": disease.replace(" ", "___"),
                                       "confidence": conf, "risk": risk,
                                       "district": dist[0], "state": dist[1]}})
        await asyncio.sleep(random.uniform(2.0, 4.0))

    dur = random.randint(45, 180)
    await _broadcast({"event_type": "CALL_ENDED", "session_id": sid,
                       "farmer_id": phone, "lang": lang, "intent": intent,
                       "payload": {"duration_s": dur}})

# ── WebSocket ────────────────────────────────────────────────────────────────
@app.websocket("/ws/events")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    ws_clients.append(websocket)
    # Auto-simulate calls periodically
    async def auto_sim():
        while True:
            await asyncio.sleep(random.uniform(8, 14))
            sid = f"auto_{uuid.uuid4().hex[:8]}"
            await _run_simulated_call(sid)
    task = asyncio.create_task(auto_sim())
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        task.cancel()
        if websocket in ws_clients:
            ws_clients.remove(websocket)

# ── Platform / MLOps ────────────────────────────────────────────────────────
@app.get("/api/v1/platform/flywheel")
async def flywheel():
    return {"decisions_remembered": random.randint(4200, 5800),
            "outcomes_resolved": random.randint(1800, 2600),
            "kg": {"n_edges": random.randint(340, 520)},
            "bandit_updates": random.randint(120, 280),
            "active_model_version": 3,
            "model_drift_ph": round(random.uniform(0.02, 0.08), 4)}

@app.get("/api/v1/platform/model/versions")
async def model_versions():
    return {"history": [
        {"version": 3, "created_at": "2026-07-01", "status": "active",
         "metrics": {"brier_score": 0.0741}},
        {"version": 2, "created_at": "2026-06-15", "status": "deprecated",
         "metrics": {"brier_score": 0.0823}},
        {"version": 1, "created_at": "2026-05-20", "status": "deprecated",
         "metrics": {"brier_score": 0.0912}},
    ]}

@app.post("/api/v1/platform/model/promote/{ver}")
async def promote(ver: int):
    return {"status": "promoted", "version": ver}

@app.post("/api/v1/platform/model/rollback")
async def rollback():
    return {"status": "rolled_back", "rolled_back_to": 2}

@app.post("/api/v1/platform/self-improve")
async def self_improve():
    return {"status": "completed", "events_ingested": random.randint(40, 120),
            "params_updated": random.randint(3, 9)}

@app.post("/api/v1/platform/feedback/{decision_id}")
async def feedback(decision_id: str):
    return {"status": "recorded", "decision_id": decision_id}

# ── B2B API ──────────────────────────────────────────────────────────────────
@app.post("/api/v1/b2b/admin/keys")
async def provision_key(customer_name: str = Query(...), tier: str = Query("ENTERPRISE")):
    key = f"cd_{tier.lower()[:3]}_{''.join(random.choices(string.ascii_lowercase+string.digits, k=16))}"
    return {"customer": customer_name, "tier": tier, "api_key": key, "created_at": datetime.utcnow().isoformat()}

@app.get("/api/v1/b2b/heatmap")
async def heatmap(state: str = Query("Telangana"), days: int = Query(30)):
    return {"state": state, "period_days": days, "generated_at": datetime.utcnow().isoformat(),
            "hotspots": [
                {"district": "Karimnagar", "lat": 18.4386, "lng": 79.1288, "disease": "Rice Blast", "cases": 47, "severity": "CRITICAL"},
                {"district": "Warangal", "lat": 17.9784, "lng": 79.5941, "disease": "Rice Brown Spot", "cases": 23, "severity": "HIGH"},
                {"district": "Nizamabad", "lat": 18.6725, "lng": 78.0940, "disease": "Cotton Leaf Curl", "cases": 15, "severity": "MEDIUM"},
            ]}

@app.get("/api/v1/b2b/alerts")
async def alerts():
    return {"alerts": [
        {"id": "ALT-001", "severity": "CRITICAL", "district": "Karimnagar", "state": "Telangana",
         "disease": "Rice Blast", "message": "3.2x surge in Rice Blast cases this week. 47 reports vs 14 last week.",
         "recommended_action": "Push advisory to ~2,300 rice farmers in district.", "created_at": datetime.utcnow().isoformat()},
        {"id": "ALT-002", "severity": "HIGH", "district": "Ludhiana", "state": "Punjab",
         "disease": "Wheat Yellow Rust", "message": "Rising Yellow Rust detections. Early intervention recommended.",
         "recommended_action": "Fungicide advisory for wheat belt.", "created_at": datetime.utcnow().isoformat()},
    ]}

# ── Agent Society ────────────────────────────────────────────────────────────
@app.get("/api/v1/agents/status")
async def agents_status():
    result = []
    for a in AGENTS:
        result.append({
            "name": a["name"], "icon": a["icon"], "domain": a["domain"],
            "status": "ACTIVE", "health_score": round(random.uniform(0.92, 0.99), 2),
            "decisions_made": random.randint(800, 2400),
            "avg_confidence": round(random.uniform(0.78, 0.95), 2),
            "memory_entries": random.randint(120, 680),
            "last_active_ms_ago": random.randint(50, 3000),
        })
    return {"agents": result, "total_active": 9, "collaboration_rounds_today": random.randint(800, 1600)}

@app.get("/api/v1/agents/transcript")
async def agents_transcript():
    now = datetime.utcnow()
    return {"transcript": [
        {"ts": (now - timedelta(seconds=12)).isoformat(), "sender": "WeatherAgent",
         "receiver": "WaterAgent", "kind": "PROPOSE",
         "message": "Forecast: 82% rain probability next 48h in Karimnagar (IMD + OWM consensus). Recommend delay irrigation."},
        {"ts": (now - timedelta(seconds=10)).isoformat(), "sender": "WaterAgent",
         "receiver": "WeatherAgent", "kind": "COUNTER",
         "message": "Soil moisture at 34% (below stress threshold 40%). If rain fails, crop stress will exceed Ky penalty. Propose partial irrigation 15mm."},
        {"ts": (now - timedelta(seconds=8)).isoformat(), "sender": "DiseaseAgent",
         "receiver": "ALL", "kind": "ALERT",
         "message": "Rice Blast posterior P(blast|evidence) = 0.87. High humidity + temperature 28°C favors sporulation. Fungicide window closing."},
        {"ts": (now - timedelta(seconds=6)).isoformat(), "sender": "RiskAgent",
         "receiver": "PlanningAgent", "kind": "ASSESS",
         "message": "Risk score 0.73 (HIGH). Dual threat: disease + water stress. Expected yield loss 18-24% without intervention. Insurance coverage: PMFBY active."},
        {"ts": (now - timedelta(seconds=4)).isoformat(), "sender": "FinanceAgent",
         "receiver": "PlanningAgent", "kind": "EVALUATE",
         "message": "Budget analysis: Fungicide (₹1,200/acre) + partial irrigation (₹800/acre) = ₹2,000/acre. ROI positive if yield saved >12%. Recommend proceed."},
        {"ts": (now - timedelta(seconds=2)).isoformat(), "sender": "PlanningAgent",
         "receiver": "ALL", "kind": "CONSENSUS",
         "message": "CONSENSUS REACHED (7/9 agents agree, confidence 0.84): Apply Tricyclazole 75WP + irrigate 15mm now. Review in 48h. SchemeAgent flagged PM-KISAN subsidy eligible."},
    ]}

# ── Decision Intelligence ────────────────────────────────────────────────────
@app.post("/api/v1/decision/irrigation")
async def irrigation_decision():
    return {
        "decision_id": f"DEC-{uuid.uuid4().hex[:8].upper()}",
        "action": "irrigate_partial",
        "irrigation_mm": 18,
        "confidence": 0.84,
        "tier": "auto",
        "pipeline": {
            "observation": {"soil_moisture_pct": 34.2, "temp_c": 28.1, "rain_prob": 0.82, "humidity_pct": 78, "sources": 4, "quality": 0.91},
            "state_estimation": {"crop_stress": 0.42, "water_deficit_mm": 22.1, "growth_stage": "tillering", "days_since_planting": 45, "kalman_sigma": 3.2},
            "bayesian_update": {"disease_posterior": {"Rice Blast": 0.87, "Brown Spot": 0.06, "Healthy": 0.05, "Unknown": 0.02}, "top_disease": "Rice Blast", "confidence": 0.87},
            "simulation": {"n_samples": 300, "horizon_days": 7, "yield_p10": 0.72, "yield_mean": 0.81, "yield_p90": 0.89, "actions_evaluated": 4},
            "optimization": {"selected_action": "irrigate_partial_18mm + fungicide", "utility_score": 0.78, "pareto_rank": 1, "constraints_satisfied": True},
            "explanation": {"primary_factor": "soil_moisture_deficit", "factor_attribution": {"soil_moisture": 0.35, "disease_risk": 0.28, "weather_forecast": 0.22, "market_price": 0.08, "budget": 0.07},
                           "counterfactual": "Without irrigation, expected yield drops from 81% to 63% (-18%)"},
            "governance": {"gates_passed": 6, "gates_total": 6, "audit_status": "APPROVED", "hitl_tier": "auto"},
        },
        "agents_consensus": {"agreeing": 7, "total": 9, "dissenting": ["SchemeAgent (abstain: no subsidy data)", "KnowledgeAgent (low confidence on tillering-stage blast)"]},
        "uncertainty": {"p10": "₹42,000/acre", "mean": "₹56,000/acre", "p90": "₹68,000/acre"},
    }

if __name__ == "__main__":
    import uvicorn
    print("\n[CropDoctor V32] Demo Server starting on http://localhost:8000\n")
    uvicorn.run(app, host="0.0.0.0", port=8000)
