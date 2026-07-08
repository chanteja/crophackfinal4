"""
engines/callbot/callbot_engine.py  —  CropDoctor V15 IVR Engine
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
DTMF-First architecture redesigned for low-literacy rural farmers
on basic mobile phones. No smartphone, no reading ability required.

Key changes from V11:
  ✓ Language selection is now the mandatory first step on every call
  ✓ ALL slot collection uses DTMF sub-menus — voice recording removed
    from the main call flow (voice only used for fallback description
    in crop diagnosis "other" symptom category)
  ✓ LPG booking completely removed from this version
  ✓ DTMF timeout raised 5s → 12s for elderly / rural users
  ✓ error_count + silence_count added for 3-strike escalation
  ✓ Universal keys: 0=repeat, *=back to menu, 9=change language
  ✓ Confirm step before every computation
  ✓ Session storage migrated to Redis (key: ivr:{call_sid}, TTL 1h)
    with HMAC compact token as offline fallback
  ✓ 18-byte slot truncation bug eliminated (Redis stores full dict)
  ✓ hmac.new() typo fixed — HMAC now uses correct stdlib call

State machine:
  STATE_LANG      → language selection (always first)
  STATE_MENU      → main 4-option menu (water / diag / market / weather)
  STATE_CONFIRM   → confirm intent before collecting slots
  STATE_COLLECT   → DTMF sub-menus per slot
  STATE_CONFIRMALL→ read back all slots, ask final confirmation
  STATE_PROCESS   → fire backend compute
  STATE_RESULT    → read result; offer repeat / SMS / menu / agent
  STATE_ERROR     → wrong-press handling + 3-strike escalation
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import struct
from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import asdict, dataclass, field
from typing import Optional

import httpx

logger = logging.getLogger("cropdoctor.callbot")

# ── Config ────────────────────────────────────────────────────────────────────
EXOTEL_SID       = os.getenv("EXOTEL_SID", "").strip()
EXOTEL_KEY       = os.getenv("EXOTEL_API_KEY", "").strip()
EXOTEL_SECRET    = os.getenv("EXOTEL_API_SECRET", "").strip()
EXOTEL_SUBDOMAIN = os.getenv("EXOTEL_SUBDOMAIN", "api.in.exotel.com")
EXOTEL_BASE      = f"https://{EXOTEL_KEY}:{EXOTEL_SECRET}@{EXOTEL_SUBDOMAIN}/v1/Accounts/{EXOTEL_SID}"

REDIS_URL        = os.getenv("REDIS_URL", "redis://localhost:6379/0")
SESSION_SECRET   = os.getenv("SESSION_SECRET", "cropdoctor-v12-hmac-secret").encode()
SESSION_TTL      = 3600  # 1 hour

AGENT_PHONE      = os.getenv("AGENT_PHONE", "09999999999")
HELPLINE         = os.getenv("HELPLINE_NUMBER", "18001234567")

MSG91_KEY        = os.getenv("MSG91_API_KEY", "").strip()

DTMF_TIMEOUT     = 12   # seconds — raised from V11's 5s
SILENCE_MAX      = 2    # repeat after N consecutive silences then escalate
ERROR_MAX        = 3    # escalate to agent after N consecutive wrong presses

# ── STD code → default language ───────────────────────────────────────────────
STD_LANG_MAP = {
    "0849": "te", "0870": "te", "0863": "te", "0866": "te",
    "0891": "te", "0877": "te",
    "0172": "pa", "0181": "pa",
    "020":  "mr", "022":  "mr",
    "011":  "hi", "0532": "hi",
}

# ── Intent codes ──────────────────────────────────────────────────────────────
INTENT_CODE = {
    "water_calc":   "watr",
    "crop_diag":    "diag",
    "market_price": "mrkt",
    "weather":      "wthr",
    "unknown":      "unkn",
}
INTENT_CODE_REV = {v: k for k, v in INTENT_CODE.items()}

# ── Telugu digit names (for any digit readback) ───────────────────────────────
TELUGU_DIGITS = {
    "0": "శూన్యం", "1": "ఒకటి",    "2": "రెండు",    "3": "మూడు",
    "4": "నాలుగు", "5": "అయిదు",   "6": "ఆరు",      "7": "ఏడు",
    "8": "ఎనిమిది","9": "తొమ్మిది",
}
HINDI_DIGITS = {
    "0": "शून्य",  "1": "एक",   "2": "दो",   "3": "तीन",
    "4": "चार",   "5": "पाँच",  "6": "छह",   "7": "सात",
    "8": "आठ",    "9": "नौ",
}


# ═════════════════════════════════════════════════════════════════════════════
# TTS STRING BANKS
# Pipe characters (|) mark natural pause points — the TTS render layer
# replaces these with <break time="1s"/> in SSML before calling Murf / gTTS.
# All strings played at 0.85x rate via SSML prosody at render time.
# ═════════════════════════════════════════════════════════════════════════════

# ── Layer 0: Language selection ───────────────────────────────────────────────
LANG_SELECT_DEFAULT = (
    "నమస్కారం! | క్రాప్ డాక్టర్‌కు స్వాగతం. |"
    " తెలుగు కోసం ఒకటి నొక్కండి. |"
    " हिंदी के लिए दो दबाएं। |"
    " For English, press three."
)
LANG_CONFIRMED = {
    "te": "తెలుగు ఎంచుకున్నారు.",
    "hi": "हिंदी चुना गया।",
    "en": "English selected.",
}

# ── Layer 1: Main menu ────────────────────────────────────────────────────────
IVR_MENU = {
    "te": (
        "ఇప్పుడు మీ పని ఎంచుకోండి. |"
        " నీటి సలహాకు ఒకటి నొక్కండి. |"
        " పంట వ్యాధికి రెండు నొక్కండి. |"
        " మండి ధరలకు మూడు నొక్కండి. |"
        " వాతావరణానికి నాలుగు నొక్కండి. |"
        " మళ్ళీ వినాలంటే శూన్యం నొక్కండి."
    ),
    "hi": (
        "अब अपना काम चुनें। |"
        " पानी की सलाह के लिए एक दबाएं। |"
        " फसल रोग के लिए दो दबाएं। |"
        " मंडी भाव के लिए तीन दबाएं। |"
        " मौसम के लिए चार दबाएं। |"
        " दोबारा सुनने के लिए शून्य दबाएं।"
    ),
    "en": (
        "Choose your service. |"
        " Press 1 for water advisory. |"
        " Press 2 for crop diagnosis. |"
        " Press 3 for market prices. |"
        " Press 4 for weather. |"
        " Press 0 to repeat."
    ),
}
IVR_MENU["pa"] = IVR_MENU["hi"]
IVR_MENU["mr"] = IVR_MENU["hi"]

# ── Intent display names ──────────────────────────────────────────────────────
INTENT_NAMES = {
    "watr": {"te": "నీటి సలహా",    "hi": "पानी की सलाह",  "en": "Water Advisory"},
    "diag": {"te": "పంట వ్యాధి",   "hi": "फसल रोग",       "en": "Crop Diagnosis"},
    "mrkt": {"te": "మండి ధరలు",    "hi": "मंडी भाव",      "en": "Market Prices"},
    "wthr": {"te": "వాతావరణం",     "hi": "मौसम",          "en": "Weather"},
}

# ── Confirmation prompt ───────────────────────────────────────────────────────
CONFIRM_PROMPT = {
    "te": "మీరు {intent} ఎంచుకున్నారు. | సరైతే ఒకటి నొక్కండి. | మార్చాలంటే రెండు నొక్కండి.",
    "hi": "आपने {intent} चुना। | सही हो तो एक दबाएं। | बदलने के लिए दो दबाएं।",
    "en": "You selected {intent}. | Press 1 to confirm. | Press 2 to change.",
}

# ── Slot prompts + DTMF maps ──────────────────────────────────────────────────
CROP_PROMPT = {
    "te": "మీ పంట ఏమిటి? | వరి కోసం ఒకటి. | పత్తి కోసం రెండు. | మిర్చి కోసం మూడు. | వేరుశనగ కోసం నాలుగు. | ఇతర పంటకు అయిదు నొక్కండి.",
    "hi": "आपकी फसल? | धान के लिए एक। | कपास के लिए दो। | मिर्च के लिए तीन। | मूँगफली के लिए चार। | अन्य के लिए पाँच।",
    "en": "Your crop? | Rice: 1. | Cotton: 2. | Chilli: 3. | Groundnut: 4. | Other: 5.",
}
CROP_MAP = {"1": "Rice", "2": "Cotton", "3": "Chilli", "4": "Groundnut", "5": "other"}

ACRES_PROMPT = {
    "te": "ఎన్ని ఎకరాలు? | రెండు కంటే తక్కువ అంటే ఒకటి. | రెండు నుండి అయిదు ఎకరాలు అంటే రెండు. | అయిదు కంటే ఎక్కువ అంటే మూడు నొక్కండి.",
    "hi": "कितने एकड़? | दो से कम: एक। | दो से पाँच: दो। | पाँच से ज़्यादा: तीन।",
    "en": "Acres? | Less than 2: press 1. | 2 to 5: press 2. | More than 5: press 3.",
}
ACRES_MAP = {"1": "1.5", "2": "3.5", "3": "7.0"}

SOIL_PROMPT = {
    "te": "మట్టి రకం? | నల్ల మట్టి కోసం ఒకటి. | ఎరుపు మట్టి కోసం రెండు. | ఇసుక మట్టి కోసం మూడు. | తెలియదు అంటే నాలుగు నొక్కండి.",
    "hi": "मिट्टी? | काली: एक। | लाल: दो। | रेतीली: तीन। | पता नहीं: चार।",
    "en": "Soil type? | Black: 1. | Red: 2. | Sandy: 3. | Unknown: 4.",
}
SOIL_MAP = {"1": "Black", "2": "Red", "3": "Sandy", "4": "Loamy"}

IRRIG_PROMPT = {
    "te": "నీరు ఎలా పెడతారు? | వరద నీరు కోసం ఒకటి. | డ్రిప్ కోసం రెండు. | స్ప్రింక్లర్ కోసం మూడు. | వర్షాధారం కోసం నాలుగు నొక్కండి.",
    "hi": "सिंचाई? | बाढ़: एक। | ड्रिप: दो। | स्प्रिंकलर: तीन। | बारिश पर: चार।",
    "en": "Irrigation? | Flood: 1. | Drip: 2. | Sprinkler: 3. | Rainfed: 4.",
}
IRRIG_MAP = {"1": "Flood", "2": "Drip", "3": "Sprinkler", "4": "Rainfed"}

DISTRICT_PROMPT = {
    "te": "మీ జిల్లా? | గుంటూరు కోసం ఒకటి. | కృష్ణా కోసం రెండు. | వరంగల్ కోసం మూడు. | కరీంనగర్ కోసం నాలుగు. | ఇతర జిల్లాకు అయిదు నొక్కండి.",
    "hi": "जिला? | गुंटूर: एक। | कृष्णा: दो। | वारंगल: तीन। | करीमनगर: चार। | अन्य: पाँच।",
    "en": "District? | Guntur: 1. | Krishna: 2. | Warangal: 3. | Karimnagar: 4. | Other: 5.",
}
DISTRICT_MAP = {"1": "Guntur", "2": "Krishna", "3": "Warangal", "4": "Karimnagar", "5": "Other"}

SYMPTOM_PROMPT = {
    "te": "పంటలో ఏ సమస్య? | ఆకులపై మచ్చలు అంటే ఒకటి. | పంట పసుపు రంగు అంటే రెండు. | పురుగులు కనబడుతున్నాయి అంటే మూడు. | పెరుగుదల తక్కువ అంటే నాలుగు. | ఇతర సమస్య అంటే అయిదు నొక్కండి.",
    "hi": "फसल में समस्या? | पत्तियों पर धब्बे: एक। | पीलापन: दो। | कीड़े: तीन। | कम वृद्धि: चार। | अन्य: पाँच।",
    "en": "Symptom? | Leaf spots: 1. | Yellowing: 2. | Insects: 3. | Stunted growth: 4. | Other: 5.",
}
SYMPTOM_MAP = {
    "1": "leaf_spots", "2": "yellowing", "3": "insects",
    "4": "stunted_growth", "5": "other",
}

SEVERITY_PROMPT = {
    "te": "సమస్య ఎంత తీవ్రంగా ఉంది? | కొంచెం అంటే ఒకటి. | మధ్యస్థంగా అంటే రెండు. | చాలా ఎక్కువ అంటే మూడు నొక్కండి.",
    "hi": "कितना गंभीर? | थोड़ा: एक। | मध्यम: दो। | बहुत ज़्यादा: तीन।",
    "en": "Severity? | Mild: 1. | Moderate: 2. | Severe: 3.",
}
SEVERITY_MAP = {"1": "mild", "2": "moderate", "3": "severe"}

# ── Confirm-all summary ───────────────────────────────────────────────────────
CONFIRM_ALL_WATER = {
    "te": "మీరు ఇచ్చిన సమాచారం: {crop} పంట. {acres} ఎకరాలు. {soil} మట్టి. {district} జిల్లా. | సరైతే ఒకటి నొక్కండి. | మళ్ళీ చేయాలంటే రెండు నొక్కండి.",
    "hi": "जानकारी: {crop} फसल। {acres} एकड़। {soil} मिट्टी। {district} जिला। | सही: एक। | फिर से: दो।",
    "en": "Summary: {crop} crop. {acres} acres. {soil} soil. {district} district. | Confirm: 1. | Restart: 2.",
}
CONFIRM_ALL_DIAG = {
    "te": "మీరు ఇచ్చిన సమాచారం: {crop} పంట. లక్షణం: {symptom}. తీవ్రత: {severity}. | సరైతే ఒకటి నొక్కండి. | మళ్ళీ చేయాలంటే రెండు నొక్కండి.",
    "hi": "जानकारी: {crop} फसल। लक्षण: {symptom}। गंभीरता: {severity}। | सही: एक। | फिर से: दो।",
    "en": "Summary: {crop} crop. Symptom: {symptom}. Severity: {severity}. | Confirm: 1. | Restart: 2.",
}

# ── Processing hold ───────────────────────────────────────────────────────────
PROCESSING_PROMPT = {
    "te": "మీ సమాచారం తీసుకుంటున్నాం. | కొంచెం ఆగండి...",
    "hi": "जानकारी ले रहे हैं। | थोड़ा रुकें...",
    "en": "Processing your request. | Please wait...",
}

# ── Post-result options ───────────────────────────────────────────────────────
RESULT_OPTIONS = {
    "te": "మళ్ళీ వినాలంటే ఒకటి. | ప్రధాన మెనూకు రెండు. | SMS పంపాలంటే ఎనిమిది. | సిబ్బందితో మాట్లాడాలంటే శూన్యం నొక్కండి.",
    "hi": "दोबारा सुनने के लिए एक। | मुख्य मेनू: दो। | SMS: आठ। | एजेंट: शून्य।",
    "en": "Repeat: 1. | Main menu: 2. | SMS: 8. | Agent: 0.",
}

# ── Market / weather quick TTS ────────────────────────────────────────────────
MARKET_RESULT = {
    "te": "మండి ధరల సమాచారం మీ ఫోన్‌కు SMS లో పంపబడింది.",
    "hi": "मंडी भाव SMS से भेजे गए।",
    "en": "Market prices sent to your phone via SMS.",
}


async def _retail_ai_market_price(crop: str, district: str, lang: str) -> str:
    """Retail AI live mandi price — cached 30min in Redis."""
    cache_key = f"retail_ai:price:{crop}:{district}"
    try:
        from backend.app.core.database import get_redis
        r = await get_redis()
        cached = await r.get(cache_key)
        if cached:
            return cached.decode()
    except: pass

    RETAIL_AI_URL = os.getenv("RETAIL_AI_URL", "")
    RETAIL_AI_KEY = os.getenv("RETAIL_AI_KEY", "")
    if not RETAIL_AI_URL:
        return MARKET_RESULT.get(lang, MARKET_RESULT["en"])  # fallback

    async with httpx.AsyncClient(timeout=5.0) as c:
        resp = await c.get(
            f"{RETAIL_AI_URL}/price",
            headers={"Authorization": f"Bearer {RETAIL_AI_KEY}"},
            params={"crop": crop, "district": district, "lang": lang},
            timeout=4.0,
        )
        resp.raise_for_status()
        data = resp.json()
        price = data.get("price_per_quintal")
        tts = {
            "te": f"{crop} మండి ధర నేడు ₹{price} క్వింటాల్‌కు.",
            "hi": f"{crop} मंडी भाव आज ₹{price} प्रति क्विंटल।",
            "en": f"{crop} mandi price today ₹{price} per quintal.",
        }.get(lang, f"Price: ₹{price}")
        try:
            await r.setex(cache_key, 1800, tts)  # 30-min cache
        except: pass
        return tts

# ── Voice fallback (ONLY for crop diag "other" symptom) ──────────────────────
VOICE_FALLBACK_PROMPT = {
    "te": "పంట సమస్య గురించి చెప్పండి. | మాట్లాడిన తర్వాత # నొక్కండి.",
    "hi": "फसल की समस्या बताएं। | बोलने के बाद # दबाएं।",
    "en": "Describe the crop problem. | Press # when done.",
}
# keep alias so existing ivr.py import does not break
VOICE_PROMPT = VOICE_FALLBACK_PROMPT

# ── Error / system messages ───────────────────────────────────────────────────
INVALID_KEY = {
    "te": "{digit} సరైన ఎంపిక కాదు. | దయచేసి ఒకటి నుండి నాలుగు వరకు నొక్కండి. | మళ్ళీ వినాలంటే శూన్యం నొక్కండి.",
    "hi": "{digit} सही नहीं। | एक से चार के बीच दबाएं। | दोबारा: शून्य।",
    "en": "Key {digit} is invalid. | Press 1 to 4. | Press 0 to repeat.",
}
SILENCE_PROMPT = {
    "te": "మీకు వినబడలేదా? | మళ్ళీ చెప్తాను.",
    "hi": "सुनाई नहीं दिया? | फिर से बताता हूँ।",
    "en": "Did you hear that? | Let me repeat.",
}
ESCALATE_PROMPT = {
    "te": "మీకు సహాయం చేయడానికి మా సిబ్బంది అందుబాటులో ఉన్నారు. | ఒక్క క్షణం ఆగండి.",
    "hi": "हमारे कर्मचारी आपकी मदद करेंगे। | एक पल रुकें।",
    "en": "Connecting you to our team. | Please hold.",
}
GENERIC_ERROR = {
    "te": "ఒక సమస్య వచ్చింది. | తర్వాత మళ్ళీ ప్రయత్నించండి. | SMS పంపబడుతుంది.",
    "hi": "एक समस्या आई। | बाद में फिर करें। | SMS भेजा जाएगा।",
    "en": "An error occurred. | Please try again later. | We will send an SMS.",
}
GOODBYE = {
    "te": "ధన్యవాదాలు! | క్రాప్ డాక్టర్‌కు కాల్ చేసినందుకు కృతజ్ఞతలు. | మంచి పంట పండించండి!",
    "hi": "धन्यवाद! | क्रॉप डॉक्टर को कॉल करने के लिए शुक्रिया।",
    "en": "Thank you for calling CropDoctor! Have a great harvest!",
}


# ═════════════════════════════════════════════════════════════════════════════
# SLOT COLLECTION PIPELINES
# ═════════════════════════════════════════════════════════════════════════════

WATER_SLOTS   = ["crop", "acres", "soil", "irrigation", "district"]
DIAG_SLOTS    = ["crop", "symptom", "severity"]
MARKET_SLOTS  = ["crop", "district"]
WEATHER_SLOTS = ["district"]

SLOT_PIPELINE = {
    "watr": WATER_SLOTS,
    "diag": DIAG_SLOTS,
    "mrkt": MARKET_SLOTS,
    "wthr": WEATHER_SLOTS,
}

SLOT_PROMPTS = {
    "crop":       (CROP_PROMPT,     CROP_MAP),
    "acres":      (ACRES_PROMPT,    ACRES_MAP),
    "soil":       (SOIL_PROMPT,     SOIL_MAP),
    "irrigation": (IRRIG_PROMPT,    IRRIG_MAP),
    "district":   (DISTRICT_PROMPT, DISTRICT_MAP),
    "symptom":    (SYMPTOM_PROMPT,  SYMPTOM_MAP),
    "severity":   (SEVERITY_PROMPT, SEVERITY_MAP),
}


def next_missing_slot(intent: str, slots: dict) -> Optional[str]:
    """Return next unfilled slot name for this intent, or None if complete."""
    for slot in SLOT_PIPELINE.get(intent, []):
        if not slots.get(slot):
            return slot
    return None


def get_slot_prompt(slot: str, lang: str) -> tuple[str, dict]:
    """Return (TTS prompt text, digit→value map) for a given slot."""
    prompts, mapping = SLOT_PROMPTS.get(
        slot,
        ({"te": "మళ్ళీ చెప్పండి.", "hi": "फिर बताएं।", "en": "Please repeat."}, {}),
    )
    return prompts.get(lang, prompts.get("en", "Please answer.")), mapping


# ═════════════════════════════════════════════════════════════════════════════
# SESSION STATE
# Primary storage: Redis  key=ivr:{call_sid}  TTL=3600s
# Fallback:        HMAC compact token (64-byte base64url)
# ═════════════════════════════════════════════════════════════════════════════

@dataclass
class SessionState:
    call_sid:      str
    caller:        str
    lang:          str  = "te"
    intent:        str  = "unkn"
    state:         str  = "lang"    # current machine state name
    slots:         dict = field(default_factory=dict)
    error_count:   int  = 0         # consecutive wrong-key presses
    silence_count: int  = 0         # consecutive DTMF timeouts
    turn:          int  = 0

    # ── Redis (async) ─────────────────────────────────────────────────────
    # V16 FIX: Removed duplicate connection pool (V15 created its own pool via
    # redis.asyncio.from_url() independent of database.py's redis_client — double
    # pool, double connections, and socket_connect_timeout=1 caused spurious fallbacks).
    # Now delegates to database.py's shared pool via get_redis().

    @staticmethod
    async def _get_redis():
        """Return the shared async Redis client from database.py, or None if unavailable."""
        try:
            from backend.app.core.database import get_redis as _db_get_redis
            return await _db_get_redis()
        except Exception as exc:
            logger.warning(f"Shared Redis unavailable ({exc}) — HMAC fallback")
            return None

    def _redis_key(self) -> str:
        return f"ivr:{self.call_sid}"

    async def save(self) -> str:
        """Persist to Redis; return Redis pointer token or HMAC fallback."""
        r = await self._get_redis()
        if r:
            try:
                await r.setex(
                    self._redis_key(), SESSION_TTL,
                    json.dumps(asdict(self), ensure_ascii=False),
                )
                return f"r:{self.call_sid}"
            except Exception as exc:
                logger.warning(f"Redis save failed ({exc}) — HMAC fallback")
        return self._encode_hmac()

    @classmethod
    async def load(cls, token: str, call_sid: str, caller: str) -> "SessionState":
        """Load from Redis or HMAC token; return fresh state on failure."""
        if token.startswith("r:"):
            r = await cls._get_redis()
            if r:
                try:
                    raw = await r.get(f"ivr:{call_sid}")
                    if raw:
                        return cls(**json.loads(raw))
                except Exception as exc:
                    logger.warning(f"Redis load failed ({exc})")
        if token and not token.startswith("r:"):
            return cls._decode_hmac(token, call_sid, caller)
        return cls(call_sid=call_sid, caller=caller)

    def with_updates(self, **kwargs) -> "SessionState":
        from dataclasses import replace
        updated = replace(self, **kwargs)
        if "slots" not in kwargs:
            updated = replace(updated, slots=dict(self.slots))
        return updated

    # ── HMAC compact token (fallback) ─────────────────────────────────────
    def _encode_hmac(self) -> str:
        lang_b   = self.lang.encode()[:2].ljust(2, b" ")
        intent_b = self.intent.encode()[:4].ljust(4, b" ")
        state_b  = self.state.encode()[:8].ljust(8, b" ")
        counters = struct.pack(">HHH", min(self.turn, 65535),
                               min(self.error_count, 65535),
                               min(self.silence_count, 65535))
        pad      = b"\x00" * 8
        payload  = lang_b + intent_b + state_b + counters + pad   # 32 bytes
        sig      = hmac.new(SESSION_SECRET, payload, hashlib.sha256).digest()
        return urlsafe_b64encode(payload + sig).decode()

    @classmethod
    def _decode_hmac(cls, token: str, call_sid: str, caller: str) -> "SessionState":
        try:
            raw     = urlsafe_b64decode(token.encode() + b"==")
            payload, sig = raw[:32], raw[32:64]
            expected = hmac.new(SESSION_SECRET, payload, hashlib.sha256).digest()
            if not hmac.compare_digest(sig, expected):
                raise ValueError("HMAC mismatch")
            lang   = payload[0:2].decode().strip()
            intent = payload[2:6].decode().strip()
            state  = payload[6:14].decode().strip()
            turn, ec, sc = struct.unpack(">HHH", payload[14:20])
            return cls(call_sid=call_sid, caller=caller, lang=lang,
                       intent=intent, state=state, turn=turn,
                       error_count=ec, silence_count=sc)
        except Exception as exc:
            logger.warning(f"HMAC decode failed ({exc}) — fresh state")
            return cls(call_sid=call_sid, caller=caller)

    # ── V11 compat aliases (async) ────────────────────────────────────────
    async def encode(self) -> str:
        return await self.save()

    @classmethod
    async def decode(cls, token: str, call_sid: str, caller: str) -> "SessionState":
        return await cls.load(token, call_sid, caller)


def detect_lang(caller: str) -> str:
    """Detect default language from caller STD code. User can override via menu."""
    local = caller.lstrip("+").lstrip("91")
    for prefix, lang in STD_LANG_MAP.items():
        if local.startswith(prefix.lstrip("0")):
            return lang
    return "hi"


# ═════════════════════════════════════════════════════════════════════════════
# EXOTEL RESPONSE BUILDERS
# ═════════════════════════════════════════════════════════════════════════════

def exotel_gather(
    tts_text:   str,
    action_url: str,
    num_digits: int = 1,
    timeout:    int = DTMF_TIMEOUT,
    finish_key: str = "",
) -> dict:
    """Build Exotel Gather response. timeout defaults to 12s (up from 5s in V11)."""
    gather: dict = {
        "@action":    action_url,
        "@method":    "POST",
        "@numDigits": str(num_digits),
        "@timeout":   str(timeout),
        "Play":       {"#text": tts_text, "@loop": "1"},
    }
    if finish_key:
        gather["@finishOnKey"] = finish_key
    return {"Response": {"Gather": gather}}


def exotel_say(
    tts_text:   str,
    next_url:   str,
    voice:      str = "woman",
    language:   str = "hi",
) -> dict:
    """
    Use Exotel built-in TTS (<Say>) for dynamic content.

    V16 FIX: <Play> requires an HTTPS MP3 URL. Dynamic result strings (water
    advisory litres, crop diagnosis, weather) were passed to <Play> as raw text
    → silent calls in production. <Say> handles text natively on Exotel's platform.

    Note: Exotel <Say> voice='woman' supports hi/en reliably. For te/pa/mr,
    use get_tts_url() for proper language synthesis when CDN is available.
    """
    return {"Response": {
        "Say":      {"#text": tts_text, "@voice": voice, "@language": language, "@loop": "1"},
        "Redirect": next_url,
    }}


def exotel_say_gather(
    tts_text:   str,
    action_url: str,
    num_digits: int = 1,
    timeout:    int = DTMF_TIMEOUT,
    language:   str = "hi",
) -> dict:
    """
    <Gather> with <Say> instead of <Play> — for dynamic TTS that has no CDN URL.

    V16 FIX: Mirrors exotel_gather() but uses <Say> so IVR result + post-result
    options are actually spoken (not silent). Used in handle_process() for
    computed results where on-demand TTS URL is unavailable.
    """
    return {"Response": {"Gather": {
        "@action":    action_url,
        "@method":    "POST",
        "@numDigits": str(num_digits),
        "@timeout":   str(timeout),
        "Say":        {"#text": tts_text, "@voice": "woman", "@language": language, "@loop": "1"},
    }}}


def exotel_play(tts_text: str, next_url: str) -> dict:
    """Play HTTPS audio URL then redirect. tts_text MUST be an HTTPS MP3 URL."""
    return {"Response": {
        "Play":     {"#text": tts_text, "@loop": "1"},
        "Redirect": next_url,
    }}


def exotel_hangup(tts_text: str = "") -> dict:
    """Play final TTS and hang up."""
    resp: dict = {"Response": {}}
    if tts_text:
        resp["Response"]["Play"] = {"#text": tts_text, "@loop": "1"}
    resp["Response"]["Hangup"] = {}
    return resp


def exotel_record(prompt: str, action_url: str, max_length: int = 15) -> dict:
    """
    Voice recording — V12 usage restricted to crop diagnosis 'other' symptom only.
    All other data collection uses DTMF sub-menus.
    """
    return {"Response": {
        "Play":   {"#text": prompt},
        "Record": {
            "@action":      action_url,
            "@maxLength":   str(max_length),
            "@finishOnKey": "#",
            "@playBeep":    "true",
        },
    }}


def exotel_transfer(agent_phone: str, tts_text: str = "") -> dict:
    """Transfer call to human agent after playing optional TTS."""
    resp: dict = {"Response": {}}
    if tts_text:
        resp["Response"]["Play"] = {"#text": tts_text, "@loop": "1"}
    resp["Response"]["Dial"] = {"Number": agent_phone}
    return resp


# ═════════════════════════════════════════════════════════════════════════════
# URL BUILDERS
# ═════════════════════════════════════════════════════════════════════════════

def _url(path: str, token: str, **extra) -> str:
    params = f"token={token}"
    for k, v in extra.items():
        params += f"&{k}={v}"
    return f"{path}?{params}"


# ═════════════════════════════════════════════════════════════════════════════
# IVR HANDLERS
# ═════════════════════════════════════════════════════════════════════════════

async def handle_inbound(
    call_sid:      str,
    caller:        str,
    session_token: Optional[str] = None,
) -> dict:
    """
    Entry point for every inbound call.
    V12: ALWAYS presents language selection first regardless of STD detection.
    """
    if session_token:
        state = await SessionState.load(session_token, call_sid, caller)
    else:
        state = SessionState(
            call_sid=call_sid, caller=caller,
            lang=detect_lang(caller), state="lang",
        )
    token = await state.save()
    return exotel_gather(
        tts_text   = LANG_SELECT_DEFAULT,
        action_url = _url("/api/v1/ivr/language", token),
    )


async def handle_language(
    call_sid: str, caller: str, digit: str, session_token: str,
) -> dict:
    """Language selection — Layer 0. digit: 1=te, 2=hi, 3=en, 0/''=repeat."""
    state    = await SessionState.load(session_token, call_sid, caller)
    lang_map = {"1": "te", "2": "hi", "3": "en"}

    if not digit or digit == "0":
        state = state.with_updates(silence_count=state.silence_count + 1)
        token = await state.save()
        return exotel_gather(LANG_SELECT_DEFAULT, _url("/api/v1/ivr/language", token))

    if digit not in lang_map:
        state = state.with_updates(error_count=state.error_count + 1)
        if state.error_count >= ERROR_MAX:
            return exotel_transfer(AGENT_PHONE, ESCALATE_PROMPT.get(state.lang, ESCALATE_PROMPT["en"]))
        token = await state.save()
        err   = INVALID_KEY.get("te", "").format(digit=digit)
        return exotel_gather(err + " | " + LANG_SELECT_DEFAULT, _url("/api/v1/ivr/language", token))

    lang  = lang_map[digit]
    state = state.with_updates(lang=lang, state="menu", error_count=0, silence_count=0)
    token = await state.save()
    tts   = LANG_CONFIRMED[lang] + " | " + IVR_MENU.get(lang, IVR_MENU["en"])
    return exotel_gather(tts, _url("/api/v1/ivr/menu", token))


async def handle_menu(
    call_sid: str, caller: str, digit: str, session_token: str,
) -> dict:
    """
    Main menu handler — Layer 1.
    V12 change: routes to confirmation prompt, NOT voice recording.
    digit: 1=water, 2=diag, 3=market, 4=weather, 0=repeat, 9=lang, ''=timeout.
    """
    state = await SessionState.load(session_token, call_sid, caller)
    lang  = state.lang
    menu  = IVR_MENU.get(lang, IVR_MENU["en"])

    # Timeout / no input
    if not digit:
        state = state.with_updates(silence_count=state.silence_count + 1)
        token = await state.save()
        if state.silence_count >= SILENCE_MAX:
            return exotel_hangup(GOODBYE.get(lang, GOODBYE["en"]))
        return exotel_gather(
            SILENCE_PROMPT.get(lang, "") + " | " + menu,
            _url("/api/v1/ivr/menu", token),
        )

    # Repeat
    if digit == "0":
        token = await state.save()
        return exotel_gather(menu, _url("/api/v1/ivr/menu", token))

    # Language change
    if digit == "9":
        state = state.with_updates(state="lang")
        token = await state.save()
        return exotel_gather(LANG_SELECT_DEFAULT, _url("/api/v1/ivr/language", token))

    intent_map = {"1": "water_calc", "2": "crop_diag", "3": "market_price", "4": "weather"}

    if digit not in intent_map:
        state = state.with_updates(error_count=state.error_count + 1)
        if state.error_count >= ERROR_MAX:
            return exotel_transfer(AGENT_PHONE, ESCALATE_PROMPT.get(lang, ESCALATE_PROMPT["en"]))
        token = await state.save()
        return exotel_gather(
            INVALID_KEY.get(lang, "").format(digit=digit),
            _url("/api/v1/ivr/menu", token),
        )

    intent_name = intent_map[digit]
    code        = INTENT_CODE[intent_name]
    display     = INTENT_NAMES.get(code, {}).get(lang, intent_name)
    state = state.with_updates(
        intent=code, state="confirm",
        error_count=0, silence_count=0, slots={},
    )
    token       = await state.save()
    confirm_tts = CONFIRM_PROMPT.get(lang, CONFIRM_PROMPT["en"]).format(intent=display)
    return exotel_gather(confirm_tts, _url("/api/v1/ivr/confirm", token))


async def handle_confirm(
    call_sid: str, caller: str, digit: str, session_token: str,
) -> dict:
    """
    Confirm intent. 1=proceed, 2/*=back to menu, 0/''=repeat.
    """
    state  = await SessionState.load(session_token, call_sid, caller)
    lang   = state.lang
    display = INTENT_NAMES.get(state.intent, {}).get(lang, state.intent)
    confirm_tts = CONFIRM_PROMPT.get(lang, CONFIRM_PROMPT["en"]).format(intent=display)

    if not digit or digit == "0":
        token = await state.save()
        return exotel_gather(confirm_tts, _url("/api/v1/ivr/confirm", token))

    if digit in ("2", "*"):
        state = state.with_updates(state="menu", error_count=0)
        token = await state.save()
        return exotel_gather(IVR_MENU.get(lang, IVR_MENU["en"]), _url("/api/v1/ivr/menu", token))

    if digit != "1":
        state = state.with_updates(error_count=state.error_count + 1)
        if state.error_count >= ERROR_MAX:
            return exotel_transfer(AGENT_PHONE, ESCALATE_PROMPT.get(lang, ESCALATE_PROMPT["en"]))
        token = await state.save()
        return exotel_gather(INVALID_KEY.get(lang, "").format(digit=digit), _url("/api/v1/ivr/confirm", token))

    # digit == "1": confirmed — start slot collection
    state = state.with_updates(state="collect", error_count=0)
    return await _next_slot_gather(state)


async def handle_collect_slot(
    call_sid: str, caller: str, digit: str,
    intent: str, slot: str, session_token: str,
) -> dict:
    """
    Handle one DTMF press for a slot collection sub-menu.
    Advances to next slot or confirm-all when pipeline complete.
    Special case: symptom="other" → voice fallback recording.
    """
    state = await SessionState.load(session_token, call_sid, caller)
    lang  = state.lang
    _, digit_map = get_slot_prompt(slot, lang)

    # Repeat / timeout
    if not digit or digit == "0":
        state = state.with_updates(silence_count=state.silence_count + 1)
        if state.silence_count >= SILENCE_MAX:
            return exotel_transfer(AGENT_PHONE, ESCALATE_PROMPT.get(lang, ESCALATE_PROMPT["en"]))
        prompt_text, _ = get_slot_prompt(slot, lang)
        token = await state.save()
        return exotel_gather(
            SILENCE_PROMPT.get(lang, "") + " | " + prompt_text,
            _url(f"/api/v1/ivr/collect/{intent}/{slot}", token),
        )

    # Back to menu
    if digit == "*":
        state = state.with_updates(state="menu", error_count=0)
        token = await state.save()
        return exotel_gather(IVR_MENU.get(lang, IVR_MENU["en"]), _url("/api/v1/ivr/menu", token))

    if digit not in digit_map:
        state = state.with_updates(error_count=state.error_count + 1)
        if state.error_count >= ERROR_MAX:
            return exotel_transfer(AGENT_PHONE, ESCALATE_PROMPT.get(lang, ESCALATE_PROMPT["en"]))
        prompt_text, _ = get_slot_prompt(slot, lang)
        token = await state.save()
        return exotel_gather(
            INVALID_KEY.get(lang, "").format(digit=digit) + " | " + prompt_text,
            _url(f"/api/v1/ivr/collect/{intent}/{slot}", token),
        )

    value     = digit_map[digit]
    new_slots = {**state.slots, slot: value}
    state     = state.with_updates(slots=new_slots, error_count=0, silence_count=0)

    # Voice fallback for "other" symptom — only case where recording is used
    if slot == "symptom" and value == "other":
        token = await state.save()
        return exotel_record(
            VOICE_FALLBACK_PROMPT.get(lang, VOICE_FALLBACK_PROMPT["en"]),
            _url("/api/v1/ivr/voice", token),
        )

    return await _next_slot_gather(state)


async def _next_slot_gather(state: SessionState) -> dict:
    """Advance to next unfilled slot or confirm-all if pipeline complete."""
    lang      = state.lang
    intent    = state.intent
    next_slot = next_missing_slot(intent, state.slots)

    if next_slot is None:
        # All slots filled — build confirm-all TTS
        token = await state.save()
        return exotel_gather(
            _confirm_all_tts(state),
            _url(f"/api/v1/ivr/confirm_all/{intent}", token),
        )

    prompt_text, _ = get_slot_prompt(next_slot, lang)
    token = await state.save()
    return exotel_gather(prompt_text, _url(f"/api/v1/ivr/collect/{intent}/{next_slot}", token))


# ── Confirm-all templates for market and weather intents ─────────────────────
CONFIRM_ALL_MARKET = {
    "te": "మీరు ఇచ్చిన సమాచారం: {crop} ధరలు. {district} జిల్లా. | సరైతే ఒకటి నొక్కండి. | మళ్ళీ చేయాలంటే రెండు నొక్కండి.",
    "hi": "जानकारी: {crop} भाव। {district} जिला। | सही: एक। | फिर से: दो।",
    "en": "Summary: {crop} prices. {district} district. | Confirm: 1. | Restart: 2.",
}
CONFIRM_ALL_WEATHER = {
    "te": "మీరు ఇచ్చిన సమాచారం: {district} జిల్లా వాతావరణం. | సరైతే ఒకటి నొక్కండి. | మళ్ళీ చేయాలంటే రెండు నొక్కండి.",
    "hi": "जानकारी: {district} जिला मौसम। | सही: एक। | फिर से: दो।",
    "en": "Summary: {district} district weather. | Confirm: 1. | Restart: 2.",
}


def _confirm_all_tts(state: SessionState) -> str:
    """
    Build confirm-all summary TTS for the collected slots.
    V13 FIX: handles wthr and mrkt intents (V12 fell through to water template,
    producing garbled TTS with '?' placeholders for irrelevant fields).
    """
    lang  = state.lang
    slots = state.slots
    if state.intent == "diag":
        tmpl = CONFIRM_ALL_DIAG.get(lang, CONFIRM_ALL_DIAG["en"])
        return tmpl.format(
            crop    = slots.get("crop", "?"),
            symptom = slots.get("symptom", "?"),
            severity= slots.get("severity", "?"),
        )
    if state.intent == "mrkt":
        tmpl = CONFIRM_ALL_MARKET.get(lang, CONFIRM_ALL_MARKET["en"])
        return tmpl.format(
            crop    = slots.get("crop", "?"),
            district= slots.get("district", "?"),
        )
    if state.intent == "wthr":
        tmpl = CONFIRM_ALL_WEATHER.get(lang, CONFIRM_ALL_WEATHER["en"])
        return tmpl.format(district=slots.get("district", "?"))
    # watr (default)
    tmpl = CONFIRM_ALL_WATER.get(lang, CONFIRM_ALL_WATER["en"])
    return tmpl.format(
        crop    = slots.get("crop", "?"),
        acres   = slots.get("acres", "?"),
        soil    = slots.get("soil", "?"),
        district= slots.get("district", "?"),
    )


async def handle_confirm_all(
    call_sid: str, caller: str, digit: str, intent: str, session_token: str,
) -> dict:
    """
    Final confirmation before compute.
    1=proceed, 2=restart slots, 0/''=repeat.
    """
    state = await SessionState.load(session_token, call_sid, caller)
    lang  = state.lang

    if not digit or digit == "0":
        token = await state.save()
        return exotel_gather(_confirm_all_tts(state), _url(f"/api/v1/ivr/confirm_all/{intent}", token))

    if digit == "2":
        state = state.with_updates(slots={}, error_count=0)
        return await _next_slot_gather(state)

    if digit != "1":
        state = state.with_updates(error_count=state.error_count + 1)
        token = await state.save()
        return exotel_gather(_confirm_all_tts(state), _url(f"/api/v1/ivr/confirm_all/{intent}", token))

    state = state.with_updates(state="process", error_count=0)
    token = await state.save()
    return exotel_play(
        PROCESSING_PROMPT.get(lang, PROCESSING_PROMPT["en"]),
        _url("/api/v1/ivr/process", token),
    )


async def handle_process(
    call_sid:      str,
    caller:        str,
    session_token: str,
    client: Optional[httpx.AsyncClient] = None,
) -> dict:
    """
    Fire backend compute for completed intent+slots.
    Returns result TTS with post-result action gather.

    V16 FIX: Dynamic computed results (water advisory litres, diagnosis, weather)
    were passed to exotel_gather() which puts them in <Play>. Exotel <Play>
    requires an HTTPS MP3 URL, not text — so every IVR result was silent in V15.

    Fix: Try get_tts_url() for a CDN MP3 URL first. If CDN unavailable, fall back
    to exotel_say_gather() which uses Exotel's native <Say> TTS element.
    """
    state   = await SessionState.load(session_token, call_sid, caller)
    intent  = INTENT_CODE_REV.get(state.intent, "unknown")
    lang    = state.lang
    _client = client or httpx.AsyncClient(timeout=15.0)

    try:
        tts = await _compute_result(state, intent, _client)
    except Exception as exc:
        logger.error(f"Process failed: {exc}")
        tts = GENERIC_ERROR.get(lang, "")
    finally:
        if not client:
            await _client.aclose()

    state = state.with_updates(state="result")
    token = await state.save()

    full_tts  = tts + " | " + RESULT_OPTIONS.get(lang, "")
    action_url = _url("/api/v1/ivr/result_action", token, cached_result=urllib.parse.quote(tts[:200]))

    # Try CDN-cached TTS URL (0ms if cached; ~800ms if synthesised on-demand)
    tts_url: Optional[str] = None
    try:
        from engines.voice.tts_cache import get_tts_url
        from backend.app.core.database import get_redis as _get_redis
        redis = await _get_redis()
        if redis:
            tts_url = await get_tts_url(full_tts, lang, redis_client=redis)
    except Exception as exc:
        logger.debug(f"TTS URL generation skipped: {exc}")

    if tts_url:
        # CDN URL available — <Play> works correctly
        return exotel_gather(tts_url, action_url)
    else:
        # CDN unavailable — use <Say> so result is actually spoken
        _say_lang = {"te": "hi", "pa": "hi", "mr": "hi"}.get(lang, lang)  # Exotel Say fallback map
        return exotel_say_gather(full_tts, action_url, language=_say_lang)


import urllib.parse as urllib  # noqa: E402  (referenced above)


async def _compute_result(
    state: SessionState,
    intent: str,
    client: httpx.AsyncClient,
) -> str:
    """
    Route to domain engine and return a TTS-ready string.

    FIX V14: compute_water_advisory_sync and get_weather_tts never existed in
    advisory_service.py — these imports caused AttributeError on every IVR
    water/weather call. Replaced with direct async calls to existing service methods.
    """
    from backend.app.services.advisory_service import (
        advisory_service,
        get_gps,       # V16: use unified district+state GPS lookup
        INDIA_CENTROID,
    )
    from backend.app.services.disease_service import DISEASE_REMEDIES

    slots = state.slots
    lang  = state.lang

    if intent == "water_calc":
        try:
            # Map IVR district name to GPS coordinates for weather lookup
            district = slots.get("district", "")
            lat, lng = get_gps(district, INDIA_CENTROID)

            result = await advisory_service.calculate_advisory(
                crop           = slots.get("crop", "Rice"),
                land_acres     = float(slots.get("acres", "1.5")),
                soil_type      = slots.get("soil", "Loamy"),
                irrigation     = slots.get("irrigation", "Flood"),
                plant_date_str = slots.get("plant_date", "2025-06-01"),
                lat            = lat,
                lng            = lng,
            )
            # Build a concise TTS summary (<30 words)
            tts_en = (
                f"{result.crop} crop needs {result.today_litres:,} litres today. "
                f"Stage: {result.growth_stage}. "
                f"Week total: {result.total_week_litres:,} litres."
            )
            tts_te = (
                f"{result.crop} పంటకు నేడు {result.today_litres:,} లీటర్లు అవసరం. "
                f"దశ: {result.growth_stage}. "
                f"వారం మొత్తం: {result.total_week_litres:,} లీటర్లు."
            )
            tts_hi = (
                f"{result.crop} फसल को आज {result.today_litres:,} लीटर चाहिए। "
                f"अवस्था: {result.growth_stage}। "
                f"सप्ताह कुल: {result.total_week_litres:,} लीटर।"
            )
            tts_map = {"te": tts_te, "hi": tts_hi, "en": tts_en}
            return tts_map.get(lang, tts_en)
        except Exception as exc:
            logger.warning(f"Water advisory IVR compute failed: {exc}")
            return GENERIC_ERROR.get(lang, "")

    elif intent == "crop_diag":
        crop     = slots.get("crop", "")
        symptom  = slots.get("symptom", "")
        severity = slots.get("severity", "mild")

        # Look up remedy by symptom keyword match (best-effort DTMF diagnosis)
        SYMPTOM_DISEASE_MAP = {
            "leaf_spots":     "Early Blight",
            "yellowing":      "Mosaic Virus",
            "insects":        "Spider Mites",
            "stunted_growth": "Mosaic Virus",
        }
        disease = SYMPTOM_DISEASE_MAP.get(symptom, "")
        remedy  = DISEASE_REMEDIES.get(disease, {})

        if remedy:
            organic_tip = remedy.get("organic", ["Use copper fungicide"])[0]
            risk        = remedy.get("risk", "Medium")
            desc_en = f"{disease} detected. Risk: {risk}. Treatment: {organic_tip}."
            desc_te = f"మీ పంటలో {disease} వ్యాధి ఉంది. ప్రమాదం: {risk}. చికిత్స: {organic_tip}."
            desc_hi = f"आपकी फसल में {disease} रोग है। खतरा: {risk}। उपचार: {organic_tip}।"
            tts_map = {"te": desc_te, "hi": desc_hi, "en": desc_en}
            return tts_map.get(lang, desc_en)

        # Unknown symptom — fall back to LLM
        return await _llm_disease_fallback(crop, symptom, severity, lang, client)

    elif intent == "market_price":
        crop = slots.get("crop", "")
        district = slots.get("district", "")
        try:
            return await _retail_ai_market_price(crop, district, lang)
        except Exception as exc:
            logger.warning(f"Retail AI failed: {exc} — using fallback")
            return MARKET_RESULT.get(lang, MARKET_RESULT["en"])

    elif intent == "weather":
        try:
            district = slots.get("district", "")
            lat, lng = get_gps(district, INDIA_CENTROID)
            weather  = await advisory_service.get_weather_forecast(lat=lat, lng=lng)
            daily    = weather.get("daily", [])
            if daily:
                today = daily[0]
                temp  = today.get("temp_day", 30)
                rain  = round(today.get("rain_prob", 10))
                desc  = today.get("description", "Partly Cloudy").title()
                tts_en = f"Weather today: {temp}°C, {rain}% rain chance. {desc}."
                tts_te = f"నేటి వాతావరణం: {temp}°C, వర్షం {rain}%. {desc}."
                tts_hi = f"आज का मौसम: {temp}°C, बारिश {rain}%। {desc}।"
                tts_map = {"te": tts_te, "hi": tts_hi, "en": tts_en}
                return tts_map.get(lang, tts_en)
        except Exception as exc:
            logger.warning(f"Weather IVR compute failed: {exc}")
        return GENERIC_ERROR.get(lang, "")

    return GENERIC_ERROR.get(lang, "")


async def _llm_disease_fallback(
    crop: str, symptom: str, severity: str, lang: str,
    client: httpx.AsyncClient,
) -> str:
    """
    Minimal Claude Haiku call for unknown crop-disease combos.
    ~60 input tokens — invoked only when DISEASE_REMEDIES dict misses.
    """
    from engines.voice.voice_engine import CLAUDE_URL, ANTHROPIC_KEY

    if not ANTHROPIC_KEY:
        return GENERIC_ERROR.get(lang, "")

    system = (
        "You are an agricultural advisor. "
        "Reply in Telugu if lang=te, Hindi if lang=hi, otherwise English. "
        "Keep the answer under 30 words."
    )
    prompt = f"lang:{lang} crop:{crop} symptom:{symptom} severity:{severity}. Brief diagnosis and remedy."

    try:
        resp = await client.post(
            CLAUDE_URL,
            headers={
                "x-api-key":         ANTHROPIC_KEY,
                "anthropic-version": "2023-06-01",
                "content-type":      "application/json",
            },
            json={
                "model":    "claude-haiku-4-5-20251001",
                "max_tokens": 80,
                "system":   system,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=8.0,
        )
        resp.raise_for_status()
        content = resp.json().get("content", [])
        return content[0].get("text", "").strip() if content else GENERIC_ERROR.get(lang, "")
    except Exception as exc:
        logger.warning(f"LLM fallback failed: {exc}")
        return GENERIC_ERROR.get(lang, "")


async def handle_result_action(
    call_sid:     str,
    caller:       str,
    digit:        str,
    result_tts:   str,
    session_token: str,
) -> dict:
    """
    Post-result navigation.
    1=repeat, 2=main menu, 8=SMS (handled in endpoint layer), 0=agent.
    """
    import urllib.parse
    state = await SessionState.load(session_token, call_sid, caller)
    lang  = state.lang
    cached = urllib.parse.quote(result_tts[:200])

    if not digit or digit == "1":
        token = await state.save()
        return exotel_gather(
            result_tts + " | " + RESULT_OPTIONS.get(lang, ""),
            _url("/api/v1/ivr/result_action", token, cached_result=cached),
        )
    if digit == "2":
        state = state.with_updates(state="menu", error_count=0, slots={})
        token = await state.save()
        return exotel_gather(IVR_MENU.get(lang, IVR_MENU["en"]), _url("/api/v1/ivr/menu", token))
    if digit == "8":
        return exotel_hangup(GOODBYE.get(lang, ""))
    if digit == "0":
        return exotel_transfer(AGENT_PHONE, ESCALATE_PROMPT.get(lang, ESCALATE_PROMPT["en"]))
    return exotel_hangup(GOODBYE.get(lang, ""))


# ── Voice turn (preserved — only for crop diag "other" symptom) ──────────────

async def _fetch_recording_with_retry(
    url: str, key: str, secret: str,
    client: httpx.AsyncClient, max_attempts: int = 5
) -> tuple[bytes, str]:
    """
    Fetch Exotel recording with exponential backoff retry.
    
    V15 FIX: Exotel transcodes recordings asynchronously after call ends.
    The recording URL is posted immediately but the file takes 2-8 seconds
    to become available. Single-attempt fetch (V14) returns 404/empty bytes.
    
    Returns: (audio_bytes, content_type)
    """
    import asyncio
    for attempt in range(max_attempts):
        try:
            resp = await client.get(url, auth=(key, secret), timeout=10.0)
            if resp.status_code == 200 and len(resp.content) > 1000:
                ct = resp.headers.get("content-type", "audio/wav")
                logger.info(f"Recording fetched on attempt {attempt+1}: {len(resp.content)}B ct={ct}")
                return resp.content, ct
            logger.warning(f"Recording attempt {attempt+1}: status={resp.status_code} size={len(resp.content)}")
        except Exception as exc:
            logger.warning(f"Recording attempt {attempt+1} failed: {exc}")
        wait = 2 ** attempt  # 1s, 2s, 4s, 8s, 16s
        await asyncio.sleep(wait)
    logger.error(f"Recording fetch failed after {max_attempts} attempts: {url}")
    return b"", "audio/wav"


async def handle_voice_turn(
    call_sid:      str,
    caller:        str,
    recording_url: str,
    session_token: str,
    client: Optional[httpx.AsyncClient] = None,
) -> tuple[dict, SessionState]:
    """
    V15: voice recording only reached via crop diagnosis 'other' symptom path.
    
    V15 fixes vs V14:
      - Recording fetch uses retry with exponential backoff (Exotel transcode latency)
      - content-type from Exotel response passed to transcribe() for correct audio decoding
      - transcribe() now uses Sarvam AI primary (not Deepgram Nova-2)
    """
    from engines.voice.voice_engine import transcribe

    state   = await SessionState.load(session_token, call_sid, caller)
    lang    = state.lang
    _client = client or httpx.AsyncClient(timeout=30.0)

    audio_bytes, src_content_type = await _fetch_recording_with_retry(
        url=recording_url, key=EXOTEL_KEY, secret=EXOTEL_SECRET, client=_client
    )
    if not audio_bytes:
        logger.error(f"Recording fetch failed: {recording_url}")
        return exotel_hangup(GENERIC_ERROR.get(lang, "")), state

    stt = await transcribe(audio_bytes, lang=lang, client=_client, src_content_type=src_content_type)
    if not stt.transcript:
        token = await state.save()
        return exotel_record(
            VOICE_FALLBACK_PROMPT.get(lang, VOICE_FALLBACK_PROMPT["en"]),
            _url("/api/v1/ivr/voice", token),
        ), state

    new_slots = {**state.slots, "symptom_desc": stt.transcript}
    state     = state.with_updates(slots=new_slots, state="process")

    if not client:
        await _client.aclose()

    token = await state.save()
    result = await handle_process(call_sid, caller, token, None)
    return result, state
