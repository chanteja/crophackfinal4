"""
app/services/telegram_service.py — Telegram Bot (PRIMARY messaging channel).
Bot: @aicropdoctoriiitmbot
Token: loaded from TELEGRAM_BOT_TOKEN env var (set in backend/.env)

v7 Fixes:
  - parse_mode "Markdown" (v1) → "HTML": Telegram's MarkdownV1 silently
    drops or malforms messages containing treatment advice text with dots,
    asterisks, or parentheses (e.g. "Mancozeb 75 WP @ 2.5 g/L"). HTML is
    reliable and predictable. All message templates updated to use <b>, <i>.
  - Command matching: changed from "keyword in cmd" (greedy substring) to
    exact word matching. "watermelon" no longer triggers water wizard.
    "weatherman" no longer triggers weather command.
  - _cmd_weather: was always using hardcoded India centroid (20.59, 78.96).
    Now attempts to use the farmer's GPS from their most recent farm record.
"""

import json
import logging
from typing import Optional

import httpx

from backend.app.core.config import settings
from backend.app.services.translation_service import translate

logger = logging.getLogger(__name__)

STATE_IDLE    = "idle"
STATE_W_CROP  = "water:crop"
STATE_W_ACRES = "water:acres"
STATE_W_SOIL  = "water:soil"
STATE_W_DATE  = "water:date"
STATE_W_IRRIG = "water:irrigation"

MENU_TEXT = {
    "en": (
        "🌱 <b>CropDoctor Menu</b>\n\n"
        "📸 Send a <b>photo</b> → Instant disease diagnosis\n"
        "💧 Type <b>water</b> → Water and irrigation advisory\n"
        "🌦️ Type <b>weather</b> → Weather risk check\n"
        "📈 Type <b>price</b> → Today's mandi prices\n"
        "👤 Type <b>profile</b> → Your farm profile\n"
        "🆘 Type <b>help</b> → This menu\n\n"
        "<i>Powered by CropDoctor AI 🤖</i>"
    ),
    "hi": (
        "🌱 <b>क्रॉप डॉक्टर मेनू</b>\n\n"
        "📸 <b>फोटो भेजें</b> → तुरंत रोग पहचान\n"
        "💧 <b>water</b> लिखें → पानी की सलाह\n"
        "🌦️ <b>weather</b> लिखें → मौसम जोखिम\n"
        "📈 <b>price</b> लिखें → आज के मंडी भाव\n"
        "👤 <b>profile</b> लिखें → अपना खेत प्रोफाइल\n"
        "🆘 <b>help</b> लिखें → यह मेनू\n\n"
        "<i>CropDoctor AI द्वारा संचालित 🤖</i>"
    ),
}


class TelegramService:

    def __init__(self):
        self._base_url = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}"

    # ── Webhook entry point ────────────────────────────────────────

    async def handle_update(self, payload: dict) -> None:
        try:
            if "message" in payload:
                await self._route_message(payload["message"])
            elif "callback_query" in payload:
                await self._handle_callback(payload["callback_query"])
        except Exception as e:
            logger.exception(f"Telegram update routing error: {e}")

    async def _route_message(self, msg: dict) -> None:
        chat_id = str(msg["chat"]["id"])
        lang    = await self._get_language(chat_id)

        if "photo" in msg:
            await self._handle_photo(chat_id, msg, lang)
        elif "text" in msg:
            await self._handle_text(chat_id, msg["text"].strip(), lang)

    # ── Handlers ──────────────────────────────────────────────────

    async def _handle_photo(self, chat_id: str, msg: dict, lang: str) -> None:
        from backend.app.services.disease_service import disease_service

        await self.send_text(chat_id, "🔍 Analysing your crop photo... (3–5 seconds)")

        try:
            file_id     = msg["photo"][-1]["file_id"]
            image_bytes = await self._download_file(file_id)
            result      = await disease_service.detect_from_bytes(image_bytes)
            remedy      = result.remedy
            confidence_bar = self._confidence_bar(result.confidence)

            if result.uncertain:
                body = (
                    "❓ <b>Low confidence result</b>\n\n"
                    "The image quality may be too low for accurate detection.\n"
                    "💡 Tip: Take photo in bright daylight, close to the leaf.\n\n"
                    "Nearest KVK: Type <b>kvk</b> for contact details."
                )
            else:
                organic  = "\n".join(f"  • {r}" for r in remedy.get("organic", [])[:3])
                chemical = "\n".join(f"  • {r}" for r in remedy.get("chemical", [])[:2])
                body = (
                    f"{remedy.get('emoji', '🌿')} <b>Disease: {result.disease}</b>\n"
                    f"Confidence: {confidence_bar} {round(result.confidence * 100)}%\n"
                    f"Risk: <b>{remedy.get('risk', 'Unknown')}</b>\n\n"
                    f"<i>{remedy.get('description', '')}</i>\n\n"
                    f"🌿 <b>Organic Treatment:</b>\n{organic}\n\n"
                    f"💊 <b>Chemical Treatment:</b>\n{chemical}\n\n"
                    f"─────────────────\n"
                    f"Was this correct? Reply /correct or /wrong"
                )

            if lang != "en":
                body = await translate(body, target_lang=lang)

            await self.send_text(chat_id, body)

        except Exception as e:
            logger.exception(f"Photo processing error for {chat_id}: {e}")
            await self.send_text(chat_id, "❌ Analysis failed. Please try a clearer photo.")

    async def _handle_text(self, chat_id: str, text: str, lang: str) -> None:
        # FIX: Use exact word matching, not substring matching.
        # "keyword in cmd" caused "watermelon" to trigger water wizard,
        # "weatherman" to trigger weather, etc.
        # Now we check if the command starts with the keyword or is an exact match.
        cmd = text.lower().lstrip("/").strip()

        # Exact command map — order matters (longer commands first)
        EXACT_COMMANDS = {
            "start":   self._cmd_start,
            "help":    self._cmd_help,
            "menu":    self._cmd_help,
            "water":   self._cmd_water_start,
            "पानी":   self._cmd_water_start,
            "weather": self._cmd_weather,
            "मौसम":   self._cmd_weather,
            "price":   self._cmd_prices,
            "prices":  self._cmd_prices,
            "भाव":    self._cmd_prices,
            "profile": self._cmd_profile,
            "correct": self._cmd_correct_feedback,
            "wrong":   self._cmd_wrong_feedback,
            "setlang": self._cmd_setlang,
            "english": lambda c, l: self._set_language(c, "en"),
            "hindi":   lambda c, l: self._set_language(c, "hi"),
            "marathi": lambda c, l: self._set_language(c, "mr"),
            "telugu":  lambda c, l: self._set_language(c, "te"),
            "punjabi": lambda c, l: self._set_language(c, "pa"),
        }

        # Check for exact match first, then "starts with" for /command args
        handler = EXACT_COMMANDS.get(cmd)
        if not handler:
            # Allow "/water rice" style commands by matching the first word
            first_word = cmd.split()[0] if cmd.split() else cmd
            handler = EXACT_COMMANDS.get(first_word)

        if handler:
            await handler(chat_id, lang)
            return

        await self._continue_conversation(chat_id, text, lang)

    async def _handle_callback(self, cq: dict) -> None:
        chat_id = str(cq["message"]["chat"]["id"])
        data    = cq.get("data", "")
        lang    = await self._get_language(chat_id)

        if data.startswith("CROP:"):
            crop = data.split(":")[1]
            await self._save_state(chat_id, STATE_W_ACRES, {"crop": crop})
            await self.send_text(chat_id, f"✅ Crop: <b>{crop}</b>\n\n🌾 How many <b>acres</b> is your farm? (e.g. 2.5)")

        await self._answer_callback(cq["id"])

    # ── Commands ──────────────────────────────────────────────────

    async def _cmd_start(self, chat_id: str, lang: str) -> None:
        welcome = (
            "🌱 <b>Welcome to CropDoctor!</b>\n\n"
            "I'm your AI farming assistant. I can:\n"
            "📸 Detect crop diseases from photos\n"
            "💧 Calculate exact water needs\n"
            "🌦️ Alert you to weather risks\n"
            "📈 Show today's mandi prices\n\n"
            "What language? Reply: <b>english</b> | <b>hindi</b> | <b>marathi</b> | <b>telugu</b> | <b>punjabi</b>"
        )
        await self.send_text(chat_id, welcome)

    async def _cmd_help(self, chat_id: str, lang: str) -> None:
        menu = MENU_TEXT.get(lang, MENU_TEXT["en"])
        await self.send_text(chat_id, menu)

    async def _cmd_water_start(self, chat_id: str, lang: str) -> None:
        from backend.app.services.advisory_service import CROP_DATA
        crops    = list(CROP_DATA.keys())
        keyboard = self._make_inline_keyboard([[c] for c in crops[:6]], prefix="CROP:")
        await self.send_text(chat_id, "💧 <b>Water Advisory</b>\n\nWhich crop are you growing?", reply_markup=keyboard)
        await self._save_state(chat_id, STATE_W_CROP)

    async def _cmd_weather(self, chat_id: str, lang: str) -> None:
        from backend.app.services.advisory_service import advisory_service
        await self.send_text(chat_id, "🌦️ Fetching weather... please wait.")
        try:
            # FIX: Try to use farmer's GPS from their most recent farm record
            lat, lng = await self._get_farmer_location(chat_id)
            result = await advisory_service.get_weather_forecast(lat=lat, lng=lng)
            daily  = result.get("daily", [])
            if daily:
                t    = daily[0]
                temp = t.get("temp_day", 30)
                rain = round(t.get("rain_prob", 10))
                desc = t.get("description", "Partly Cloudy").title()
                body = (
                    f"🌦️ <b>Today's Weather</b>\n\n"
                    f"🌡️ Temperature: {temp}°C\n"
                    f"🌧️ Rain probability: {rain}%\n"
                    f"☁️ {desc}\n\n"
                )
                if temp > 38: body += "⚠️ <b>Heat Alert:</b> Water crops early morning and evening.\n"
                if rain > 70: body += "ℹ️ <b>Rain Expected:</b> Skip irrigation today.\n"
                if temp <= 38 and rain <= 70: body += "✅ <b>Conditions normal.</b> Maintain regular schedule.\n"
                if lang != "en": body = await translate(body, lang)
                await self.send_text(chat_id, body)
        except Exception:
            await self.send_text(chat_id, "❌ Weather unavailable. Try again later.")

    async def _get_farmer_location(self, chat_id: str):
        """Try to get farmer's GPS from their profile. Falls back to India centroid."""
        try:
            from backend.app.core.database import AsyncSessionLocal
            from backend.app.models.models import Farmer, Farm
            from sqlalchemy import select
            async with AsyncSessionLocal() as db:
                stmt = (
                    select(Farm)
                    .join(Farmer, Farmer.id == Farm.farmer_id)
                    .where(Farmer.telegram_id == chat_id)
                    .where(Farm.lat.isnot(None))
                    .order_by(Farm.created_at.desc())
                    .limit(1)
                )
                farm = (await db.execute(stmt)).scalar_one_or_none()
                if farm:
                    return farm.lat, farm.lng
        except Exception:
            pass
        return 20.5937, 78.9629  # India centroid fallback

    async def _cmd_prices(self, chat_id: str, lang: str) -> None:
        from backend.app.services.market_service import market_service
        try:
            prices = await market_service.get_top_prices()
            lines  = ["📈 <b>Today's Mandi Prices (₹/quintal)</b>\n"]
            for p in prices[:8]:
                icon = "📈" if p.get("trend") == "up" else "📉" if p.get("trend") == "down" else "➡️"
                msp  = f"MSP: ₹{p.get('msp', 'N/A')}" if p.get("msp") else ""
                lines.append(f"{icon} <b>{p['commodity']}</b>: ₹{p['modal_price']} {msp}".strip())
            lines.append(f"\n<i>Updated: {prices[0].get('price_date', 'Today')}</i>" if prices else "")
            lines.append("<i>Source: Agmarknet / data.gov.in</i>")
            body = "\n".join(lines)
            if lang != "en": body = await translate(body, lang)
            await self.send_text(chat_id, body)
        except Exception:
            await self.send_text(chat_id, "❌ Price data unavailable. Try again in a few minutes.")

    async def _cmd_profile(self, chat_id: str, lang: str) -> None:
        await self.send_text(chat_id, "👤 <b>Your Profile</b>\n\nView and update: https://cropdoctor.app/profile")

    async def _cmd_correct_feedback(self, chat_id: str, lang: str) -> None:
        await self.send_text(chat_id, "✅ Thank you! This helps train our AI model. 🙏")

    async def _cmd_wrong_feedback(self, chat_id: str, lang: str) -> None:
        await self.send_text(chat_id, "🙏 Sorry about that! Can you describe the symptoms? This helps us improve.")

    async def _continue_conversation(self, chat_id: str, text: str, lang: str) -> None:
        """Multi-step water advisory wizard."""
        state, context = await self._get_state(chat_id)

        if state == STATE_W_ACRES:
            try:
                acres = float(text)
                assert 0.1 <= acres <= 10000
                context["acres"] = acres
                await self._save_state(chat_id, STATE_W_SOIL, context)
                from backend.app.services.advisory_service import SOIL_MULTIPLIER
                await self.send_text(chat_id, f"✅ {acres} acres noted.\n\n🌍 Soil type?\n{' | '.join(SOIL_MULTIPLIER.keys())}")
            except (ValueError, AssertionError):
                await self.send_text(chat_id, "⚠️ Enter valid acres. Example: <b>2.5</b>")

        elif state == STATE_W_SOIL:
            from backend.app.services.advisory_service import SOIL_MULTIPLIER
            matched = next((s for s in SOIL_MULTIPLIER if s.lower() in text.lower()), None)
            if matched:
                context["soil"] = matched
                await self._save_state(chat_id, STATE_W_DATE, context)
                await self.send_text(chat_id, f"✅ Soil: <b>{matched}</b>\n\n📅 When did you plant? (YYYY-MM-DD)")
            else:
                await self.send_text(chat_id, f"⚠️ Options: {' | '.join(SOIL_MULTIPLIER.keys())}")

        elif state == STATE_W_DATE:
            try:
                from datetime import datetime
                datetime.strptime(text.strip(), "%Y-%m-%d")
                context["plant_date"] = text.strip()
                await self._save_state(chat_id, STATE_W_IRRIG, context)
                from backend.app.services.advisory_service import IRRIGATION_SAVING
                await self.send_text(chat_id, f"✅ Date noted.\n\n🚿 Irrigation type?\n{' | '.join(IRRIGATION_SAVING.keys())}")
            except ValueError:
                await self.send_text(chat_id, "⚠️ Format: YYYY-MM-DD. Example: <b>2024-10-15</b>")

        elif state == STATE_W_IRRIG:
            from backend.app.services.advisory_service import IRRIGATION_SAVING, advisory_service
            matched = next((i for i in IRRIGATION_SAVING if i.lower() in text.lower()), None)
            if matched:
                context["irrigation"] = matched
                await self._save_state(chat_id, STATE_IDLE)
                await self.send_text(chat_id, "⏳ Calculating your water advisory...")
                try:
                    result = await advisory_service.calculate_advisory(
                        crop=context["crop"], land_acres=context["acres"],
                        soil_type=context["soil"], irrigation=matched,
                        plant_date_str=context["plant_date"],
                    )
                    body = self._format_water_result(result)
                    if lang != "en": body = await translate(body, lang)
                    await self.send_text(chat_id, body)
                except Exception as e:
                    await self.send_text(chat_id, f"❌ Calculation failed: {e}")
            else:
                await self.send_text(chat_id, f"⚠️ Options: {' | '.join(IRRIGATION_SAVING.keys())}")
        else:
            await self._cmd_help(chat_id, lang)

    def _format_water_result(self, result) -> str:
        lines = []
        for d in result.seven_day_schedule[:5]:
            icon = "💧" if d["irrigate"] else "⏭️"
            lines.append(f"{icon} <b>{d['date']}</b>: {d['litres']}L — {d['timing']}")
        risk_lines = "\n".join(
            f"{'🔴' if r['level'] == 'High' else '🟡'} {r['type']}: {r['tip']}"
            for r in result.risks[:2]
        )
        return (
            f"💧 <b>Water Advisory — {result.crop}</b>\n"
            f"Stage: {result.growth_stage} (Day {result.days_since_planting})\n\n"
            f"🚿 <b>Today: {result.today_litres:,} litres</b>\n"
            f"📅 <b>Week total: {result.total_week_litres:,} litres</b>\n\n"
            f"📆 <b>5-Day Schedule:</b>\n" + "\n".join(lines) + "\n\n"
            f"⚠️ <b>Weather Alerts:</b>\n{risk_lines}"
        )

    async def _cmd_setlang(self, chat_id: str, lang: str) -> None:
        await self.send_text(
            chat_id,
            "🌐 <b>Choose your language:</b>\n\n"
            "Reply with:\n"
            "• <b>english</b> — English\n"
            "• <b>hindi</b> — हिंदी\n"
            "• <b>marathi</b> — मराठी\n"
            "• <b>telugu</b> — తెలుగు\n"
            "• <b>punjabi</b> — ਪੰਜਾਬੀ"
        )

    async def _set_language(self, chat_id: str, lang_code: str) -> None:
        lang_names = {"en": "English", "hi": "हिंदी", "mr": "मराठी", "te": "తెలుగు", "pa": "ਪੰਜਾਬੀ"}
        try:
            from backend.app.core.database import redis_client
            if redis_client:
                await redis_client.set(f"tg:lang:{chat_id}", lang_code)
        except Exception as e:
            logger.warning(f"Language preference save failed: {e}")
        name = lang_names.get(lang_code, lang_code)
        await self.send_text(chat_id, f"✅ Language set to <b>{name}</b>. Type /help to see the menu.")

    # ── Telegram API helpers ───────────────────────────────────────

    async def send_text(self, chat_id: str, text: str, reply_markup: Optional[dict] = None) -> None:
        if not settings.TELEGRAM_BOT_TOKEN:
            logger.info(f"[Telegram→{chat_id}]: {text[:80]}...")
            return
        # FIX: parse_mode HTML — far more reliable than MarkdownV1 for treatment advice text
        # MarkdownV1 silently drops/malforms text with dots, asterisks, or parentheses
        payload = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        await self._post("sendMessage", payload)

    async def _download_file(self, file_id: str) -> bytes:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(
                f"{self._base_url}/getFile",
                params={"file_id": file_id},
            )
            resp.raise_for_status()
            file_path = resp.json()["result"]["file_path"]
            dl = await client.get(
                f"https://api.telegram.org/file/bot{settings.TELEGRAM_BOT_TOKEN}/{file_path}"
            )
            dl.raise_for_status()
            return dl.content

    async def _answer_callback(self, callback_query_id: str) -> None:
        await self._post("answerCallbackQuery", {"callback_query_id": callback_query_id})

    async def _post(self, method: str, payload: dict) -> None:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(f"{self._base_url}/{method}", json=payload)
            if resp.status_code >= 400:
                logger.error(f"Telegram API error {resp.status_code}: {resp.text[:200]}")

    def _make_inline_keyboard(self, rows: list, prefix: str = "") -> dict:
        keyboard = [
            [{"text": item, "callback_data": f"{prefix}{item}"} for item in row]
            for row in rows
        ]
        return {"inline_keyboard": keyboard}

    def _confidence_bar(self, confidence: float) -> str:
        filled = round(confidence * 10)
        return "█" * filled + "░" * (10 - filled)

    # ── State management (Redis-backed) ───────────────────────────

    async def _save_state(self, chat_id: str, state: str, context: dict = None) -> None:
        data = json.dumps({"state": state, "context": context or {}})
        try:
            from backend.app.core.database import redis_client
            if redis_client:
                await redis_client.setex(f"tg:state:{chat_id}", 3600, data)
        except Exception as e:
            logger.warning(f"Redis state save failed: {e}")

    async def _get_state(self, chat_id: str):
        try:
            from backend.app.core.database import redis_client
            if redis_client:
                raw = await redis_client.get(f"tg:state:{chat_id}")
                if raw:
                    d = json.loads(raw)
                    return d.get("state", STATE_IDLE), d.get("context", {})
        except Exception:
            pass
        return STATE_IDLE, {}

    async def _get_language(self, chat_id: str) -> str:
        try:
            from backend.app.core.database import redis_client
            if redis_client:
                lang = await redis_client.get(f"tg:lang:{chat_id}")
                if lang:
                    return lang
        except Exception:
            pass
        return "en"


telegram_service = TelegramService()
