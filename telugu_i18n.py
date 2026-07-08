"""
telugu_i18n.py — Telugu language support for CropDoctor standalone bot.

Provides:
  1. STRINGS_TE  — static pre-translated Telugu UI strings (no API needed)
  2. translate_te() — HF IndicTrans2 translation for dynamic content (optional)
  3. tts_telugu() — gTTS Telugu text-to-speech → bytes (MP3)
  4. stt_whisper() — HF Whisper STT for Telugu voice messages → str

All functions are additive. Nothing in this module modifies existing code paths.
Install extras: pip install gTTS>=2.5 (TTS) — everything else uses existing deps.
"""

import io
import logging
import os
from typing import Optional

import httpx

logger = logging.getLogger("cropdoctor.telugu")

# ── HuggingFace endpoints ──────────────────────────────────────────────────────
_HF_TOKEN  = os.getenv("HF_API_TOKEN", "").strip()
_TRANS_URL = "https://api-inference.huggingface.co/models/ai4bharat/indictrans2-en-indic-1B"
_STT_URL   = "https://api-inference.huggingface.co/models/openai/whisper-large-v3"

# ── Static Telugu UI strings (pre-translated, zero-latency, no API required) ──

MENU_TE = (
    "🌱 <b>క్రాప్ డాక్టర్ మెనూ</b>\n\n"
    "📸 <b>ఫోటో పంపండి</b> → పంట రోగ నిర్ధారణ\n"
    "💧 <b>నీరు</b> అని టైప్ చేయండి → నీటి సలహా\n"
    "🌦️ <b>వాతావరణం</b> అని టైప్ చేయండి → వాతావరణ హెచ్చరిక\n"
    "📈 <b>ధర</b> అని టైప్ చేయండి → నేటి మండి ధరలు\n"
    "👤 <b>profile</b> అని టైప్ చేయండి → మీ ప్రొఫైల్\n"
    "🌐 <b>setlang</b> అని టైప్ చేయండి → భాష మార్చుకోండి\n"
    "🆘 <b>help</b> అని టైప్ చేయండి → ఈ మెనూ\n\n"
    "<i>CropDoctor AI ద్వారా నడపబడుతోంది 🤖</i>"
)

START_TE = (
    "🌱 <b>క్రాప్ డాక్టర్‌కు స్వాగతం!</b>\n\n"
    "నేను మీ AI వ్యవసాయ సహాయకుడిని. నేను చేయగలను:\n"
    "📸 ఫోటోల నుండి పంట రోగాలు గుర్తించడం\n"
    "💧 ఖచ్చితమైన నీటి అవసరాలు లెక్కించడం\n"
    "🌦️ వాతావరణ ప్రమాదాల గురించి హెచ్చరించడం\n"
    "📈 నేటి మండి ధరలు చూపించడం\n\n"
    "భాష ఎంచుకోండి. జవాబు ఇవ్వండి: "
    "<b>english</b> | <b>hindi</b> | <b>marathi</b> | <b>telugu</b> | <b>punjabi</b>"
)

SETLANG_TE = (
    "🌐 <b>మీ భాష ఎంచుకోండి:</b>\n\n"
    "జవాబు ఇవ్వండి:\n"
    "• <b>english</b> — English\n"
    "• <b>hindi</b> — हिंदी\n"
    "• <b>marathi</b> — मराठी\n"
    "• <b>telugu</b> — తెలుగు\n"
    "• <b>punjabi</b> — ਪੰਜਾਬੀ"
)

LANG_SET_TE = "✅ భాష <b>తెలుగు</b>కు మార్చబడింది. మెనూ చూడటానికి /help టైప్ చేయండి."

PHOTO_WAIT_TE = "🔍 మీ పంట ఫోటో విశ్లేషిస్తున్నాను... (3–5 సెకన్లు)"

PHOTO_LOW_CONF_TE = (
    "❓ <b>తక్కువ విశ్వాసనీయత ఫలితం</b>\n\n"
    "చిత్రం నాణ్యత సరిపోకపోవచ్చు.\n"
    "💡 <b>మెరుగైన ఫలితాల కోసం సూచనలు:</b>\n"
    "  • తేజస్వి పగటి వెలుతురులో ఫోటో తీయండి\n"
    "  • ప్రభావితమైన ఆకుకు దగ్గరగా వెళ్ళండి\n"
    "  • ఆకు మొత్తం ఫ్రేమ్‌లో ఉండేలా చూసుకోండి\n\n"
    "స్పష్టమైన ఫోటోతో మళ్ళీ ప్రయత్నించండి."
)

DISEASE_TMPL_TE = (
    "{emoji} <b>రోగం: {disease}</b>\n"
    "విశ్వాసనీయత: {bar} {pct}%\n"
    "ప్రమాదం: <b>{risk}</b>\n\n"
    "<i>{desc}</i>\n\n"
    "🌿 <b>సేంద్రీయ చికిత్స:</b>\n{organic}\n\n"
    "💊 <b>రసాయన చికిత్స:</b>\n{chemical}\n\n"
    "─────────────────\n"
    "ఇది సరైనదా? /correct లేదా /wrong అని జవాబివ్వండి"
)

CORRECT_TE = "✅ ధన్యవాదాలు! ఇది మా AI మోడల్‌ను మెరుగుపరచడంలో సహాయపడుతుంది. 🙏"
WRONG_TE   = "🙏 క్షమించండి! లక్షణాలు వివరించండి — మేము మెరుగుపడతాం."

WATER_CROP_TE = "💧 <b>నీటి సలహా</b>\n\nమీరు పండిస్తున్న పంట ఏది?"
WATER_ACRES_TE = "✅ {crop} గుర్తించబడింది.\n\n🌾 మీ పొలం ఎన్ని <b>ఎకరాలు</b>? (ఉదా: 2.5)"
WATER_ACRES_ERR_TE = "⚠️ సరైన ఎకరాల సంఖ్య నమోదు చేయండి. ఉదాహరణ: <b>2.5</b>"
WATER_SOIL_TE  = "✅ {acres} ఎకరాలు నమోదైంది.\n\n🌍 <b>నేల రకం?</b>\n{options}"
WATER_SOIL_ERR_TE = "⚠️ ఎంపికలు: {options}"
WATER_DATE_TE  = "✅ నేల: <b>{soil}</b>\n\n📅 మీరు నాటిన తేదీ? (YYYY-MM-DD)"
WATER_DATE_ERR_TE = "⚠️ ఆకృతి: YYYY-MM-DD. ఉదాహరణ: <b>2024-10-15</b>"
WATER_IRRIG_TE = "✅ తేదీ నమోదైంది.\n\n🚿 <b>సేద్యపు విధానం?</b>\n{options}"
WATER_IRRIG_ERR_TE = "⚠️ ఎంపికలు: {options}"
WATER_CALC_TE  = "⏳ నీటి సలహా లెక్కిస్తున్నాను..."
WATER_RESULT_TE = (
    "💧 <b>నీటి సలహా — {crop}</b>\n"
    "దశ: {stage} (రోజు {day})\n\n"
    "🚿 <b>నేడు: {today:,} లీటర్లు</b>\n"
    "📅 <b>వారం మొత్తం: {week:,} లీటర్లు</b>\n\n"
    "సేద్యపు విధానం: {irrig} | నేల: {soil}\n\n"
    "💡 సూచన: ఉదయం 6–8 గంటలకు నీరు పెట్టడం ఉత్తమం."
)
WATER_CALC_ERR_TE = "❌ లెక్కింపు విఫలమైంది: {err}"

WEATHER_WAIT_TE = "🌦️ వాతావరణ సమాచారం తెస్తున్నాను... వేచి ఉండండి."
WEATHER_TMPL_TE = (
    "🌦️ <b>నేటి వాతావరణం</b>\n\n"
    "🌡️ ఉష్ణోగ్రత: {temp}°C\n"
    "🌧️ వర్షం సంభావ్యత: {rain}%\n"
    "☁️ {desc}\n\n"
    "{alert}"
)
WEATHER_HEAT_TE  = "⚠️ <b>వేడి హెచ్చరిక:</b> ఉదయం మరియు సాయంత్రం నీరు పెట్టండి.\n"
WEATHER_RAIN_TE  = "ℹ️ <b>వర్షం సంభావ్యం:</b> నేడు సేద్యం వద్దు.\n"
WEATHER_NORM_TE  = "✅ <b>వాతావరణం సాధారణంగా ఉంది.</b> నిత్య షెడ్యూల్ కొనసాగించండి.\n"
WEATHER_DEMO_TE  = "\n<i>⚠️ డెమో డేటా. జీవంత వాతావరణానికి OPENWEATHER_API_KEY సెట్ చేయండి.</i>"
WEATHER_ERR_TE   = "❌ వాతావరణ సమాచారం అందుబాటులో లేదు. తర్వాత ప్రయత్నించండి."

PRICE_HEADER_TE = "📈 <b>నేటి మండి ధరలు (₹/క్వింటాల్)</b>\n"
PRICE_FOOTER_TE = "\n<i>మూలం: Agmarknet / data.gov.in (సూచన ధరలు)</i>"

PROFILE_TE = (
    "👤 <b>మీ ప్రొఫైల్</b>\n\n"
    "పూర్తి ప్రొఫైల్ నిర్వహణ వెబ్ డ్యాష్‌బోర్డ్‌లో అందుబాటులో ఉంది.\n"
    "🌐 సందర్శించండి: https://cropdoctor.app/profile"
)

PHOTO_ERR_TE   = "❌ విశ్లేషణ విఫలమైంది. దయచేసి స్పష్టమైన ఫోटో ప్రయత్నించండి."
UNKNOWN_CMD_TE  = "❓ అర్థం కాలేదు. మెనూ చూడటానికి /help అని టైప్ చేయండి."

VOICE_PROMPT_TE = (
    "🎤 మీ వాయిస్ నోట్ అందుకున్నాను.\n"
    "HF_API_TOKEN సెట్ చేస్తే Telugu STT (మాట గుర్తింపు) చేయబడుతుంది.\n"
    "ప్రస్తుతానికి దయచేసి టెక్స్ట్ సందేశం పంపండి."
)
VOICE_TRANSCRIBED_TE = "🎤 గుర్తించబడింది: <i>{text}</i>"

# ── Telugu translations for water advisory wizard ─────────────────────────────

CROP_NAMES_TE = {
    "Wheat":     "గోధుమ",
    "Rice":      "వరి",
    "Cotton":    "పత్తి",
    "Maize":     "మొక్కజొన్న",
    "Sugarcane": "చెరకు",
    "Soybean":   "సోయాబీన్",
    "Tomato":    "టమాటా",
    "Potato":    "బంగాళాదుంప",
    "Onion":     "ఉల్లిపాయ",
    "Groundnut": "వేరుశనగ",
    "Mustard":   "ఆవాలు",
    "Chilli":    "మిరపకాయ",
    "Bajra":     "సజ్జలు",
    "Jowar":     "జొన్నలు",
}

SOIL_NAMES_TE = {
    "Sandy":  "ఇసుక నేల",
    "Loamy":  "గరుగు నేల",
    "Clayey": "బంక నేల",
    "Black":  "నల్ల నేల",
    "Red":    "ఎర్ర నేల",
}

IRRIGATION_NAMES_TE = {
    "Flood":            "వరద సేద్యం",
    "Furrow":           "కాలువ సేద్యం",
    "Sprinkler":        "స్ప్రింక్లర్",
    "Drip":             "డ్రిప్ సేద్యం",
    "Sub-surface Drip": "భూగర్భ డ్రిప్",
}

# Growth stage translations
GROWTH_STAGE_TE = {
    "Pre-planting":       "నాటడానికి ముందు",
    "Early / Germination": "ప్రారంభ / మొలకెత్తడం",
    "Mid / Vegetative":    "మధ్య / శాఖీయ దశ",
    "Late / Maturation":   "చివరి / పక్వ దశ",
    "Post-harvest":        "పంట కోత తర్వాత",
}


# ── HuggingFace IndicTrans2 translation (standalone, no Redis) ────────────────

async def translate_te(text: str) -> str:
    """
    Translate English text → Telugu via HF IndicTrans2.
    Returns original English if HF_API_TOKEN not set or API unavailable.
    """
    if not _HF_TOKEN or len(text) > 1000:
        return text
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                _TRANS_URL,
                headers={"Authorization": f"Bearer {_HF_TOKEN}"},
                json={"inputs": text, "parameters": {"src_lang": "eng_Latn", "tgt_lang": "tel_Telu"}},
            )
            if resp.status_code == 503:
                import asyncio
                await asyncio.sleep(3)
                resp = await client.post(
                    _TRANS_URL,
                    headers={"Authorization": f"Bearer {_HF_TOKEN}"},
                    json={"inputs": text, "parameters": {"src_lang": "eng_Latn", "tgt_lang": "tel_Telu"}},
                )
            resp.raise_for_status()
            result = resp.json()
        return result[0].get("translation_text", text) if isinstance(result, list) else text
    except Exception as e:
        logger.warning(f"IndicTrans2 Telugu failed: {e}")
        return text


# ── HuggingFace Whisper STT for Telugu voice messages ────────────────────────

async def stt_whisper_te(audio_bytes: bytes) -> Optional[str]:
    """
    Transcribe Telugu OGG/voice bytes → text via HF Whisper large-v3.
    Returns None if unavailable.
    """
    if not _HF_TOKEN:
        return None
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                _STT_URL,
                headers={
                    "Authorization": f"Bearer {_HF_TOKEN}",
                    "Content-Type": "audio/ogg",
                },
                content=audio_bytes,
                params={"language": "te"},
            )
            if resp.status_code == 503:
                import asyncio
                await asyncio.sleep(5)
                resp = await client.post(
                    _STT_URL,
                    headers={"Authorization": f"Bearer {_HF_TOKEN}", "Content-Type": "audio/ogg"},
                    content=audio_bytes,
                    params={"language": "te"},
                )
            resp.raise_for_status()
            data = resp.json()
        return data.get("text", "").strip() or None
    except Exception as e:
        logger.warning(f"Whisper STT Telugu failed: {e}")
        return None


# ── gTTS Telugu TTS → MP3 bytes ───────────────────────────────────────────────

def tts_telugu(text: str) -> Optional[bytes]:
    """
    Convert Telugu text → MP3 bytes using gTTS.
    Returns None if gTTS not installed or text is empty.
    Install: pip install gTTS>=2.5
    """
    if not text.strip():
        return None
    try:
        from gtts import gTTS  # type: ignore
        buf = io.BytesIO()
        gTTS(text=text, lang="te", slow=False).write_to_fp(buf)
        buf.seek(0)
        return buf.read()
    except ImportError:
        logger.debug("gTTS not installed — Telugu TTS disabled. pip install gTTS")
        return None
    except Exception as e:
        logger.warning(f"gTTS Telugu TTS failed: {e}")
        return None


# ── Helpers ───────────────────────────────────────────────────────────────────

def strip_html(text: str) -> str:
    """Remove HTML tags for TTS input (gTTS doesn't render HTML)."""
    import re
    return re.sub(r"<[^>]+>", "", text)
