from fastapi import APIRouter
from backend.app.api.v1.endpoints import advisory, decision, disease, farmer, market, webhooks
from backend.app.api.v1.endpoints.ivr import router as ivr_router
from backend.app.api.v1.endpoints.ivr_streaming import router as ivr_streaming_router
from backend.app.api.v1.endpoints.b2b import router as b2b_router
from agrilearn.api.routes import router as platform_router
from twin.api.routes import router as twin_router
from agents.api.routes import router as agents_router
from causal.api.routes import router as causal_router
from foundation.api.routes import router as foundation_router
from world.api.routes import router as world_router
from network.api.routes import router as network_router
from validation.api.routes import router as validation_router
from explain.api.routes import router as explain_router
from enterprise.api.routes import router as enterprise_router
from resilience.api.routes import router as resilience_router

router = APIRouter()

# ── Dynamic Prefix Correction for Custom Sub-routers ───────────────────────
# Custom package routers specify prefix="/api/v1/...", but since they are
# included here, and this router is included in main.py under "/api/v1",
# the prefix becomes doubled (/api/v1/api/v1/...). We strip the duplicate.
custom_routers = [
    ivr_streaming_router, b2b_router, platform_router, twin_router,
    agents_router, causal_router, foundation_router, world_router,
    network_router, validation_router, explain_router, enterprise_router,
    resilience_router
]
for r in custom_routers:
    if getattr(r, "prefix", "").startswith("/api/v1/"):
        r.prefix = r.prefix[7:]  # remove "/api/v1" (leave leading slash)
    for route in getattr(r, "routes", []):
        if getattr(route, "path", "").startswith("/api/v1/"):
            route.path = route.path[7:]  # remove "/api/v1" (leave leading slash)

router.include_router(advisory.router,        prefix="/advisory",  tags=["advisory"])
router.include_router(decision.router,        prefix="/decision",  tags=["decision"])  # V20: Decision Intelligence
router.include_router(disease.router,         prefix="/disease",   tags=["disease"])
router.include_router(farmer.router,          prefix="/farmer",    tags=["farmer"])
router.include_router(market.router,          prefix="/market",    tags=["market"])
router.include_router(webhooks.router,        prefix="/webhooks",  tags=["webhooks"])
router.include_router(ivr_router,             prefix="/ivr",       tags=["ivr"])
router.include_router(ivr_streaming_router)   # V17: Twilio Media Streams
router.include_router(b2b_router)             # V17: B2B heatmap API
router.include_router(platform_router)        # V21: Learning Platform
router.include_router(twin_router)            # V23: Real-Time Digital Twin
router.include_router(agents_router)          # V24: Multi-Agent Reasoning
router.include_router(causal_router)          # V25: Causal Reasoning
router.include_router(foundation_router)      # V26: Foundation Model
router.include_router(world_router)           # V27: Worldwide Deployment
router.include_router(network_router)         # V28: Network Intelligence
router.include_router(validation_router)      # V29: Validation Framework
router.include_router(explain_router)         # V30: Explanation Layer
router.include_router(enterprise_router)      # V31: Enterprise Control Plane
router.include_router(resilience_router)      # V32: Resilience Layer
