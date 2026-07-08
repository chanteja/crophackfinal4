"""
backend/app/services/disease_service.py — CropDoctor V15

NEW FILE — V15 (was missing; caused ImportError in callbot_engine.py)

Provides DISEASE_REMEDIES dict and DiseaseService for disease diagnosis,
remedy lookup, and ML result enrichment.
"""

import logging
from typing import Optional

logger = logging.getLogger("cropdoctor.disease")

# ── Canonical disease remedy database ────────────────────────────────────────
DISEASE_REMEDIES: dict = {
    "Early Blight": {
        "telugu":   "ప్రారంభ బ్లైట్: రాగి ఆక్సీక్లోరైడ్ 2.5గ్రా/లీ చల్లండి. వేప నూనె 3మి.లీ/లీ పిచికారీ చేయండి.",
        "hindi":    "अर्ली ब्लाइट: कॉपर ऑक्सीक्लोराइड 2.5 ग्राम/लीटर का छिड़काव करें। नीम तेल 3 मिली/लीटर।",
        "english":  "Apply copper oxychloride 2.5g/L. Spray neem oil 3mL/L. Remove infected leaves.",
        "organic":  ["Copper oxychloride 50WP at 2.5g/L", "Neem oil spray 3mL/L every 7 days"],
        "chemical": ["Mancozeb 75WP at 2g/L", "Chlorothalonil 75WP at 2g/L"],
        "risk":     "High",
        "crops":    ["Tomato", "Potato", "Groundnut"],
        "symptoms": ["dark spots", "yellowing", "brown lesions", "concentric rings"],
    },
    "Late Blight": {
        "telugu":   "లేట్ బ్లైట్: మెటాలాక్సిల్ 0.2% పిచికారీ. తడి వాతావరణంలో జాగ్రత్త.",
        "hindi":    "लेट ब्लाइट: मेटालैक्सिल 0.2% का छिड़काव करें।",
        "english":  "Spray Metalaxyl + Mancozeb 0.25% immediately. Remove and destroy infected plants.",
        "organic":  ["Copper-based fungicide", "Remove infected plants immediately"],
        "chemical": ["Metalaxyl 8% + Mancozeb 64WP at 2.5g/L", "Cymoxanil 8% + Mancozeb 64WP"],
        "risk":     "Very High",
        "crops":    ["Potato", "Tomato"],
        "symptoms": ["water-soaked lesions", "white mold", "rapid wilting"],
    },
    "Mosaic Virus": {
        "telugu":   "మొజాయిక్ వైరస్: సోకిన మొక్కలు తొలగించండి. పురుగుల నివారణకు ఇమిడాక్లోప్రిడ్.",
        "hindi":    "मोज़ेक वायरस: संक्रमित पौधों को हटाएं। कीट नियंत्रण के लिए इमिडाक्लोप्रिड।",
        "english":  "Remove infected plants. Control aphid vectors with Imidacloprid 17.8SL 0.3mL/L.",
        "organic":  ["Remove infected plants", "Neem oil for aphid vector control 3mL/L"],
        "chemical": ["Imidacloprid 17.8SL at 0.3mL/L (for vectors)", "Thiamethoxam 25WG"],
        "risk":     "Medium",
        "crops":    ["Rice", "Cotton", "Chilli", "Tomato"],
        "symptoms": ["mosaic pattern", "curling leaves", "stunted growth", "yellow-green mottling"],
    },
    "Blast": {
        "telugu":   "బ్లాస్ట్: ట్రైసైక్లాజోల్ 0.6గ్రా/లీ పిచికారీ చేయండి.",
        "hindi":    "ब्लास्ट: ट्राइसाइक्लाजोल 0.6 ग्राम/लीटर का छिड़काव करें।",
        "english":  "Spray Tricyclazole 75WP at 0.6g/L. Drain field for 3 days. Avoid excess nitrogen.",
        "organic":  ["Trichoderma harzianum seed treatment", "Silicon-based foliar spray"],
        "chemical": ["Tricyclazole 75WP at 0.6g/L", "Isoprothiolane 40EC at 1.5mL/L"],
        "risk":     "High",
        "crops":    ["Rice"],
        "symptoms": ["diamond-shaped lesions", "gray center", "brown border", "neck rot"],
    },
    "Spider Mites": {
        "telugu":   "స్పైడర్ మైట్స్: అబమెక్టిన్ 0.5మి.లీ/లీ పిచికారీ. ఆకు కింది భాగం పిచికారీ అవసరం.",
        "hindi":    "स्पाइडर माइट्स: एबामेक्टिन 0.5 मिली/लीटर। पत्तियों की निचली सतह पर छिड़काव।",
        "english":  "Spray Abamectin 1.8EC at 0.5mL/L. Focus on leaf undersides. Repeat after 10 days.",
        "organic":  ["Neem oil 3mL/L + soap 1mL/L", "Predatory mites (Phytoseiidae) release"],
        "chemical": ["Abamectin 1.8EC at 0.5mL/L", "Spiromesifen 22.9SC at 0.8mL/L"],
        "risk":     "Medium",
        "crops":    ["Cotton", "Tomato", "Chilli", "Brinjal"],
        "symptoms": ["stippling", "webbing", "bronze coloration", "leaf curl"],
    },
    "Powdery Mildew": {
        "telugu":   "పౌడరీ మిల్డ్యూ: సల్ఫర్ 80WP 2గ్రా/లీ పిచికారీ.",
        "hindi":    "पाउडरी मिल्ड्यू: सल्फर 80WP 2 ग्राम/लीटर का छिड़काव।",
        "english":  "Apply Sulfur 80WP at 2g/L or Hexaconazole 5EC at 1mL/L. Avoid overhead irrigation.",
        "organic":  ["Sulfur 80WP at 2g/L", "Baking soda 5g/L + neem oil 3mL/L"],
        "chemical": ["Hexaconazole 5EC at 1mL/L", "Propiconazole 25EC at 1mL/L"],
        "risk":     "Medium",
        "crops":    ["Wheat", "Chilli", "Tomato", "Cucumber"],
        "symptoms": ["white powdery coating", "leaf yellowing", "premature drop"],
    },
    "Bacterial Leaf Blight": {
        "telugu":   "బ్యాక్టీరియల్ లీఫ్ బ్లైట్: స్ట్రెప్టోమైసిన్ + టెట్రాసైక్లిన్ 500పిపిఎం పిచికారీ.",
        "hindi":    "बैक्टीरियल लीफ ब्लाइट: स्ट्रेप्टोमाइसिन + टेट्रासाइक्लिन 500ppm का छिड़काव।",
        "english":  "Spray Streptomycin + Tetracycline 500ppm. Drain stagnant water. Avoid leaf injury.",
        "organic":  ["Copper hydroxide 77WP at 2g/L", "Remove infected plant debris"],
        "chemical": ["Streptomycin sulfate 90SP at 0.5g/L", "Copper oxychloride 50WP at 2.5g/L"],
        "risk":     "High",
        "crops":    ["Rice"],
        "symptoms": ["water-soaked margins", "yellowish streaks", "kresek", "wilting"],
    },
    "Stem Borer": {
        "telugu":   "స్టెమ్ బోరర్: క్లోర్‌పైరిఫాస్ 2మి.లీ/లీ పిచికారీ. గుడ్లు నష్టపరచండి.",
        "hindi":    "स्टेम बोरर: क्लोरपाइरीफोस 2 मिली/लीटर। अंडे नष्ट करें।",
        "english":  "Apply Chlorpyrifos 20EC at 2mL/L. Remove egg masses. Use light traps.",
        "organic":  ["Trichogramma egg parasitoid release", "Neem seed kernel extract 5%"],
        "chemical": ["Chlorpyrifos 20EC at 2mL/L", "Carbofuran 3G at 10kg/acre"],
        "risk":     "High",
        "crops":    ["Rice", "Sugarcane", "Maize"],
        "symptoms": ["deadheart", "whitear", "yellowing tillers", "bore holes", "frass"],
    },
    "Aphids": {
        "telugu":   "ఆఫిడ్స్: ఇమిడాక్లోప్రిడ్ 0.3మి.లీ/లీ. పసుపు జిగురు ఉచ్చులు వాడండి.",
        "hindi":    "एफिड्स: इमिडाक्लोप्रिड 0.3 मिली/लीटर। पीले चिपचिपे ट्रैप का उपयोग।",
        "english":  "Spray Imidacloprid 17.8SL at 0.3mL/L. Use yellow sticky traps. Introduce ladybird beetles.",
        "organic":  ["Neem oil 3mL/L", "Yellow sticky traps", "Ladybird beetle release"],
        "chemical": ["Imidacloprid 17.8SL at 0.3mL/L", "Thiamethoxam 25WG at 0.3g/L"],
        "risk":     "Medium",
        "crops":    ["Cotton", "Wheat", "Mustard", "Chilli"],
        "symptoms": ["sticky honeydew", "sooty mold", "curling leaves", "stunting"],
    },
    "Yellowing": {
        "telugu":   "ఆకులు పసుపు: నత్రజని లోపం లేదా నీటి ఎక్కువగా ఉంటే. యూరియా 2% పిచికారీ చేయండి.",
        "hindi":    "पीली पत्तियाँ: नाइट्रोजन की कमी या जलभराव। यूरिया 2% का छिड़काव करें।",
        "english":  "Check for nitrogen deficiency or waterlogging. Spray Urea 2% foliar. Ensure proper drainage.",
        "organic":  ["Vermicompost application", "Green manure incorporation"],
        "chemical": ["Urea 2% foliar spray", "NPK 19:19:19 at 5g/L"],
        "risk":     "Low",
        "crops":    ["Rice", "Wheat", "Cotton", "Maize"],
        "symptoms": ["yellow leaves", "chlorosis", "pale green", "interveinal yellowing"],
    },
    "Unknown": {
        "telugu":   "వ్యాధి గుర్తించబడలేదు. దయచేసి ఫోటో పంపండి లేదా సమీప వ్యవసాయ శాఖని సంప్రదించండి.",
        "hindi":    "रोग की पहचान नहीं हुई। कृपया फोटो भेजें या कृषि विभाग से संपर्क करें।",
        "english":  "Disease not identified. Please send a photo or contact your local agriculture office.",
        "organic":  [],
        "chemical": [],
        "risk":     "Unknown",
        "crops":    [],
        "symptoms": [],
    },
}


class DiseaseService:
    """Lookup and enrichment for crop disease remedies."""

    def get_remedy(self, disease_name: str, lang: str = "en") -> dict:
        """Return remedy info for a detected disease. Fuzzy match on name."""
        remedy = DISEASE_REMEDIES.get(disease_name)
        if not remedy:
            # Fuzzy: check symptoms overlap
            lower = disease_name.lower()
            for name, info in DISEASE_REMEDIES.items():
                if any(s in lower for s in info.get("symptoms", [])):
                    remedy = info
                    disease_name = name
                    break
        if not remedy:
            remedy = DISEASE_REMEDIES["Unknown"]
            disease_name = "Unknown"

        lang_text = remedy.get(lang) or remedy.get("english", "")
        return {
            "disease":      disease_name,
            "advice_text":  lang_text,
            "organic":      remedy.get("organic", []),
            "chemical":     remedy.get("chemical", []),
            "risk_level":   remedy.get("risk", "Unknown"),
            "affected_crops": remedy.get("crops", []),
        }

    def get_all_diseases(self) -> list:
        return [k for k in DISEASE_REMEDIES if k != "Unknown"]

    def get_by_crop(self, crop: str) -> list:
        return [
            name for name, info in DISEASE_REMEDIES.items()
            if any(crop.lower() in c.lower() for c in info.get("crops", []))
        ]

    def get_by_symptom(self, symptom: str) -> Optional[str]:
        lower = symptom.lower()
        for name, info in DISEASE_REMEDIES.items():
            if any(lower in s for s in info.get("symptoms", [])):
                return name
        return None


disease_service = DiseaseService()
