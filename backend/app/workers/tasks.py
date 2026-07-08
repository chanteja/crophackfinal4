"""
backend/app/workers/tasks.py — CropDoctor V17 Celery Tasks
V17 additions: nightly_outbreak_detection, morning_advisory_push,
refresh_heatmap_cache, weekly_b2b_report, onnx_retrain_trigger, cleanup_old_sessions
"""
from __future__ import annotations
import asyncio, logging, os
from celery import Celery
from celery.schedules import crontab

logger = logging.getLogger("cropdoctor.tasks")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

app = Celery("cropdoctor", broker=REDIS_URL, backend=REDIS_URL)
app.conf.update(
    task_serializer="json", result_serializer="json",
    accept_content=["json"], timezone="Asia/Kolkata", enable_utc=True,
    worker_prefetch_multiplier=1, task_acks_late=True,
    task_reject_on_worker_lost=True, task_track_started=True,
    beat_schedule={
        "nightly-outbreak-detection": {
            "task": "backend.app.workers.tasks.nightly_outbreak_detection",
            "schedule": crontab(hour=2, minute=0),
        },
        "morning-advisory-push": {
            "task": "backend.app.workers.tasks.morning_advisory_push",
            "schedule": crontab(hour=5, minute=30),
        },
        "refresh-heatmap-cache": {
            "task": "backend.app.workers.tasks.refresh_heatmap_cache",
            "schedule": crontab(minute=0, hour="*/6"),
        },
        "weekly-b2b-report": {
            "task": "backend.app.workers.tasks.weekly_b2b_report",
            "schedule": crontab(day_of_week=0, hour=6, minute=0),
        },
        "onnx-retrain-trigger": {
            "task": "backend.app.workers.tasks.onnx_retrain_trigger",
            "schedule": crontab(day_of_week=1, hour=1, minute=0),
        },
        "cleanup-old-sessions": {
            "task": "backend.app.workers.tasks.cleanup_old_sessions",
            "schedule": crontab(hour=0, minute=30),
        },
        "daily-weather-cache-refresh": {
            "task": "backend.app.workers.tasks.refresh_weather_cache",
            "schedule": crontab(hour=4, minute=0),
        },
        "daily-market-price-fetch": {
            "task": "backend.app.workers.tasks.fetch_market_prices",
            "schedule": crontab(hour=7, minute=0),
        },
        # V22: continual self-improvement control cycle (guard/rollback + retrain)
        "continual-self-improve": {
            "task": "backend.app.workers.tasks.continual_self_improve",
            "schedule": crontab(minute=15, hour="*/6"),
        },
        # V23: drain the digital-twin event stream into live state (streaming)
        "twin-stream-consumer": {
            "task": "backend.app.workers.tasks.twin_stream_consumer",
            "schedule": crontab(minute="*"),
        },
        # V28: hourly network outbreak surveillance + knowledge diffusion
        "network-surveillance": {
            "task": "backend.app.workers.tasks.network_surveillance",
            "schedule": crontab(minute=45),
        },
    }
)

def _run(coro):
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                return pool.submit(asyncio.run, coro).result()
        return loop.run_until_complete(coro)
    except RuntimeError:
        return asyncio.run(coro)

async def _get_db_session():
    from backend.app.core.database import AsyncSessionLocal
    return AsyncSessionLocal()

async def _send_telegram_alert(message: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    channel = os.getenv("TELEGRAM_ALERT_CHANNEL", "")
    if not token or not channel:
        return
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": channel, "text": message, "parse_mode": "Markdown"}
            )
    except Exception as exc:
        logger.warning(f"Telegram alert failed: {exc}")

async def _send_sms(phone: str, message: str) -> None:
    sid = os.getenv("TWILIO_ACCOUNT_SID", "")
    tok = os.getenv("TWILIO_AUTH_TOKEN", "")
    frm = os.getenv("TWILIO_PHONE_NUMBER", "")
    if not sid: return
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                auth=(sid, tok), data={"From": frm, "To": phone, "Body": message}
            )
    except Exception as exc:
        logger.warning(f"SMS failed to {phone}: {exc}")

@app.task(name="backend.app.workers.tasks.nightly_outbreak_detection", bind=True, max_retries=3)
def nightly_outbreak_detection(self):
    async def _inner():
        from backend.app.services.heatmap_service import compute_outbreak_alerts
        from sqlalchemy import text
        async with await _get_db_session() as db:
            alerts = await compute_outbreak_alerts(db)
            for a in alerts:
                await db.execute(text("""
                    INSERT INTO outbreak_alerts
                        (district, state, disease_key, crop, cases_week, surge_factor, alert_type, notified, created_at)
                    VALUES (:district,:state,:disease,:crop,:cases,:surge,:atype,false,NOW())
                    ON CONFLICT DO NOTHING
                """), {"district":a["district"],"state":a["state"],"disease":a["disease"],
                       "crop":a.get("crop",""),"cases":a["cases_this_week"],
                       "surge":a.get("surge_factor",1.0),"atype":a.get("alert_type","SURGE")})
            await db.commit()
            if alerts:
                msg = f"🚨 *CropDoctor*: {len(alerts)} outbreak(s) detected\n" + \
                      "".join(f"• {a['disease']} in {a['district']} — {a['cases_this_week']} cases\n" for a in alerts[:5])
                await _send_telegram_alert(msg)
        return {"alerts": len(alerts)}
    try: return _run(_inner())
    except Exception as exc: self.retry(exc=exc, countdown=300)

@app.task(name="backend.app.workers.tasks.morning_advisory_push", bind=True, max_retries=2)
def morning_advisory_push(self):
    async def _inner():
        from sqlalchemy import text
        async with await _get_db_session() as db:
            result = await db.execute(text("""
                SELECT oa.id, oa.district, oa.disease_key
                FROM outbreak_alerts oa
                WHERE oa.notified = false AND oa.created_at > NOW() - INTERVAL '24 hours'
                LIMIT 10
            """))
            alerts = result.mappings().all()
            pushed = 0
            for alert in alerts:
                disease = alert["disease_key"].replace("___"," ").replace("_"," ")
                result2 = await db.execute(
                    text("SELECT phone, language FROM farmers WHERE district = :d LIMIT 500"),
                    {"d": alert["district"]}
                )
                farmers = result2.mappings().all()
                sms_tasks = []
                for f in farmers:
                    lang = f.get("language","te")
                    if lang == "te":
                        msg = f"⚠️ క్రాప్ డాక్టర్: {alert['district']}లో {disease} వ్యాప్తి. 18001234567కి కాల్ చేయండి."
                    else:
                        msg = f"⚠️ CropDoctor: {disease} spreading in {alert['district']}. Call 18001234567."
                    sms_tasks.append(_send_sms(f["phone"], msg))
                    pushed += 1
                if sms_tasks:
                    await asyncio.gather(*sms_tasks, return_exceptions=True)
                await db.execute(text("UPDATE outbreak_alerts SET notified=true WHERE id=:id"),{"id":alert["id"]})
            await db.commit()
        return {"notified": pushed}
    try: return _run(_inner())
    except Exception as exc: self.retry(exc=exc, countdown=600)

@app.task(name="backend.app.workers.tasks.refresh_heatmap_cache")
def refresh_heatmap_cache():
    async def _inner():
        from backend.app.services.heatmap_service import get_district_heatmap, get_state_summary
        STATES = ["Andhra Pradesh","Telangana","Punjab","Maharashtra",
                  "Madhya Pradesh","Karnataka","Tamil Nadu","Uttar Pradesh"]
        async with await _get_db_session() as db:
            await get_district_heatmap(db, days_back=30)
            for state in STATES:
                await get_state_summary(db, state=state)
        return {"states": len(STATES)}
    return _run(_inner())

@app.task(name="backend.app.workers.tasks.weekly_b2b_report")
def weekly_b2b_report():
    async def _inner():
        from backend.app.services.heatmap_service import generate_weekly_report
        import json, redis.asyncio as aioredis
        from dataclasses import asdict
        STATES = ["Andhra Pradesh","Telangana","Punjab","Maharashtra",
                  "Karnataka","Tamil Nadu","Madhya Pradesh","Rajasthan"]
        async with await _get_db_session() as db:
            report = await generate_weekly_report(db, STATES)
        r = aioredis.from_url(REDIS_URL, decode_responses=True)
        await r.setex("weekly_report:latest", 7*86400, json.dumps(asdict(report), default=str))
        await r.aclose()
        return {"report_id": report.report_id}
    return _run(_inner())

@app.task(name="backend.app.workers.tasks.onnx_retrain_trigger")
def onnx_retrain_trigger():
    async def _inner():
        import redis.asyncio as aioredis
        r = aioredis.from_url(REDIS_URL, decode_responses=True)
        n = await r.llen("label:queue")
        await r.aclose()
        if n >= 100:
            await _send_telegram_alert(f"🔬 *CropDoctor ML*: {n} labeled images ready. Triggering ONNX retrain.")
        return {"retrain": n >= 100, "queue_len": n}
    return _run(_inner())

@app.task(name="backend.app.workers.tasks.cleanup_old_sessions")
def cleanup_old_sessions():
    async def _inner():
        import redis.asyncio as aioredis
        r = aioredis.from_url(REDIS_URL, decode_responses=True)
        await r.ltrim("call_log", 0, 99999)
        await r.ltrim("label:queue", 0, 9999)
        await r.aclose()
        return {"cleaned": True}
    return _run(_inner())

@app.task(name="backend.app.workers.tasks.refresh_weather_cache")
def refresh_weather_cache():
    async def _inner():
        from backend.app.services.advisory_service import get_weather_data
        from sqlalchemy import text
        async with await _get_db_session() as db:
            result = await db.execute(
                text("SELECT DISTINCT lat, lng FROM farmers WHERE lat IS NOT NULL LIMIT 200"))
            rows = result.mappings().all()
        n = 0
        for row in rows:
            try:
                await get_weather_data(row["lat"], row["lng"])
                n += 1
            except Exception: pass
        return {"districts": n}
    return _run(_inner())

@app.task(name="backend.app.workers.tasks.fetch_market_prices")
def fetch_market_prices():
    async def _inner():
        try:
            from backend.app.services.market_service import MarketService
            await MarketService().refresh_all_prices()
            return {"status": "ok"}
        except Exception as exc:
            return {"status": "error", "error": str(exc)}
    return _run(_inner())


# ── V20 FIX: deliver_sms / process_image_async were imported by ivr.py but
#    never defined — crash-on-import of the ENTIRE v1 API router in V19.
#    (ivr.py line 43: `from backend.app.workers.tasks import deliver_sms,
#    process_image_async` → ImportError → app fails to boot.)

@app.task(name="backend.app.workers.tasks.deliver_sms", bind=True,
          max_retries=2, default_retry_delay=10)
def deliver_sms(self, phone: str, message: str, lang: str = "en"):
    """Deliver a (pre-localized) SMS. Retries twice on transient failure."""
    async def _inner():
        await _send_sms(phone, message)
        return {"delivered_to": phone, "lang": lang}
    try:
        return _run(_inner())
    except Exception as exc:
        raise self.retry(exc=exc)


@app.task(name="backend.app.workers.tasks.process_image_async", bind=True,
          max_retries=1, default_retry_delay=15)
def process_image_async(self, image_b64: str, caller: str, call_sid: str,
                        lang: str = "en", crop: str = ""):
    """
    Async disease detection for images received via IVR/WhatsApp webhook:
    decode → ONNX detection → remedy lookup → SMS result to the farmer.
    Failure path sends an apology SMS rather than silently dropping the image.
    """
    async def _inner():
        import base64
        image_bytes = base64.b64decode(image_b64)
        from engines.vision.onnx_engine import detect_disease
        from backend.app.services.disease_service import DiseaseService

        result = await detect_disease(image_bytes, call_sid=call_sid)
        remedy = DiseaseService().get_remedy(result.common_name, lang=lang)
        lang_key = {"te": "telugu", "hi": "hindi"}.get(lang, "english")
        remedy_text = remedy.get(lang_key) or remedy.get("english") or result.prevention
        msg = (f"CropDoctor: {result.common_name} "
               f"({result.confidence * 100:.0f}%). {remedy_text}")[:320]
        await _send_sms(caller, msg)
        return {"call_sid": call_sid, "disease": result.common_name,
                "confidence": result.confidence}
    try:
        return _run(_inner())
    except Exception as exc:
        logger.error(f"process_image_async failed sid={call_sid}: {exc}")
        try:
            _run(_send_sms(caller, "CropDoctor: We could not analyze your photo. "
                                   "Please send a clearer image in good light."))
        except Exception:
            pass
        raise self.retry(exc=exc)


@app.task(name="backend.app.workers.tasks.continual_self_improve", bind=True, max_retries=1)
def continual_self_improve(self):
    """Automatic retraining scheduler: hydrate the warm platform, run one
    self-improvement control cycle (feature-drift check → guard/rollback →
    triggered retrain), and persist the resulting learner state.

    Idempotent and safe: if no trigger fires it is a cheap no-op; every model
    change it makes is versioned and reversible.
    """
    async def _inner():
        from agrilearn.api.deps import ensure_hydrated, get_platform, persist
        await ensure_hydrated()
        platform = get_platform()
        result = platform.self_improve_step()
        await persist()
        logger.info("continual_self_improve: %s", result)
        return result

    try:
        return _run(_inner())
    except Exception as exc:  # pragma: no cover
        logger.error("continual_self_improve failed: %s", exc)
        raise self.retry(exc=exc, countdown=300)


@app.task(name="backend.app.workers.tasks.twin_stream_consumer", bind=True, max_retries=0)
def twin_stream_consumer(self):
    """Streaming inbound path for the digital twin: drain a batch of TwinEvents
    from the Redis ``twin.events`` stream and fold each into live state. Runs
    every minute; a long-running worker can call the same consume loop tighter.

    Producers (weather poller, satellite ingester, sensor gateway, IVR/Telegram
    farmer actions) publish to the stream; this consumer keeps the twin in sync.
    """
    async def _inner():
        import redis.asyncio as aioredis
        from twin.bus import RedisStreamBus
        from twin.api.deps import ensure_hydrated, get_twin, persist_event

        await ensure_hydrated()
        twin = get_twin()
        redis = aioredis.from_url(REDIS_URL, decode_responses=True)
        bus = RedisStreamBus(redis)
        await bus.ensure_group()

        processed = {"n": 0}

        def _handle(event):
            twin.ingest(event)
            processed["n"] += 1

        # drain up to ~10 batches per run
        for _ in range(10):
            got = await bus.consume(_handle, count=100, block_ms=200)
            if got == 0:
                break
        logger.info("twin_stream_consumer processed %d events", processed["n"])
        return processed["n"]

    try:
        return _run(_inner())
    except Exception as exc:  # pragma: no cover
        logger.error("twin_stream_consumer failed: %s", exc)
        return 0


@app.task(name="backend.app.workers.tasks.network_surveillance", bind=True, max_retries=1)
def network_surveillance(self):
    """Hourly collective surveillance: scan every crop for regional outbreaks,
    diffuse pre-emptive alerts to predicted at-risk cells, and diffuse validated
    practices across the region graph. Operates only on anonymized aggregates.
    """
    async def _inner():
        from network.api.deps import get_network
        net = get_network()
        crops = sorted({c.crop for c in net.repo.contributions()})
        detected, alerts, practices = 0, 0, 0
        for crop in crops or [None]:
            res = net.detect_outbreaks(crop)
            detected += len(res["outbreaks"])
            alerts += len(res["alerts_diffused"])
            practices += len(net.diffuse_knowledge(crop))
        logger.info("network_surveillance: %d outbreaks, %d alerts, %d practices",
                    detected, alerts, practices)
        return {"outbreaks": detected, "alerts": alerts, "practices": practices}
    try:
        return _run(_inner())
    except Exception as exc:  # pragma: no cover
        logger.error("network_surveillance failed: %s", exc)
        return {}
