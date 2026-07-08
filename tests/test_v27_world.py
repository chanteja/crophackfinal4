"""
tests/test_v27_world.py — V27 Worldwide Deployment test suite.

Pure-logic, no DB / no network. Proves the platform generalises to any crop,
country, climate, unit and language THROUGH CONFIGURATION — including the
headline guarantee: a brand-new country is supported by adding a pack file, with
zero code changes.

Run: pytest tests/test_v27_world.py -q
"""

import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from world.config_loader import config_dir
from world.localization import Localization
from world.ontology.climate_ontology import ClimateOntology
from world.ontology.crop_ontology import CropOntology
from world.policy_engine import PolicyEngine
from world.registry import CountryRegistry
from world.service import WorldService
from world.units import UnitRegistry


# ── crop ontology ────────────────────────────────────────────────────────────

def test_crop_resolution_across_languages():
    co = CropOntology()
    assert co.resolve("paddy") == "rice"
    assert co.resolve("dhan") == "rice"          # Hindi
    assert co.resolve("arroz") == "rice"         # Spanish/Portuguese
    assert co.resolve("corn") == "maize"
    assert co.resolve("makka") == "maize"        # Hindi
    assert co.physics_key("sorghum") == "Jowar"  # maps to physics engine
    assert co.local_name("rice", "te") == "vari"


def test_unknown_crop_falls_back_by_category():
    co = CropOntology()
    assert co.physics_key("chickpea") in {"Soybean", "Rice"}   # legume fallback
    assert co.resolve("banana") == "banana"


# ── climate ontology ─────────────────────────────────────────────────────────

def test_climate_zone_agronomic_defaults():
    cl = ClimateOntology()
    d = cl.agronomic_defaults("BWh")
    assert d["irrigation_dependent"] is True and d["et0_typical_mm_day"] > 6
    assert "Aw" in cl.zones_for("IN")


# ── unit conversion ──────────────────────────────────────────────────────────

def test_unit_conversions_area_yield_temp_currency():
    u = UnitRegistry()
    assert u.convert(1, "acre", "hectare") == pytest.approx(0.4047, abs=1e-3)
    assert u.convert(1, "rai", "hectare") == pytest.approx(0.16, abs=1e-6)
    assert u.convert(1, "mu", "m2") == pytest.approx(666.667, abs=1e-2)
    # crop-specific bushel
    assert u.convert(40, "bushel/acre", "tonne/hectare", crop="wheat") == \
        pytest.approx(2.69, abs=0.02)
    assert u.convert(0, "C", "F") == 32
    assert u.convert(100, "USD", "INR") == pytest.approx(8300, abs=1)


def test_regional_unit_override():
    default = UnitRegistry().convert(1, "bigha", "m2")
    rajasthan = UnitRegistry(overrides={"area": {"bigha": 1618.0}}).convert(1, "bigha", "m2")
    assert default != rajasthan and rajasthan == pytest.approx(1618.0)


def test_incompatible_units_raise():
    with pytest.raises(ValueError):
        UnitRegistry().convert(1, "kg", "acre")


# ── localization ─────────────────────────────────────────────────────────────

def test_localization_translate_and_fallback():
    L = Localization()
    assert "सिंचाई" in L.translate("advisory.irrigate", "hi", amount=20, unit="mm")
    assert L.translate("advisory.irrigate", "es", amount=20, unit="mm").startswith("Riegue")
    # Arabic lacks 'advisory.sell' → falls back to English
    assert L.translate("advisory.sell", "ar", crop="rice", price="X").startswith("Good")
    assert L.is_rtl("ar") and not L.is_rtl("en")


def test_locale_number_formatting():
    L = Localization()
    assert L.format_number(12345678.5, "en") == "12,345,678.50"   # western grouping
    assert L.format_number(12345678.5, "hi") == "1,23,45,678.50"  # Indian grouping
    assert L.format_currency(50000, "INR", "hi").startswith("₹")


# ── policy engine ────────────────────────────────────────────────────────────

def test_policy_engine_ban_limit_restrict():
    pack = CountryRegistry().get("IN")
    pe = PolicyEngine(pack)
    assert not pe.is_allowed("stubble_burning")
    assert any(d.verdict == "block" for d in pe.evaluate(inputs=["endosulfan"]))
    assert pe.cap_variable("nitrogen_kg_ha", 250) == 200.0
    # restriction is climate-conditional
    assert any(d.verdict == "restrict"
               for d in pe.evaluate(action="irrigation", climate_zone="BWh"))
    assert not pe.evaluate(action="irrigation", climate_zone="Cfa")


# ── registry + end-to-end ────────────────────────────────────────────────────

def test_registry_discovers_shipped_countries():
    assert set(CountryRegistry().countries()) >= {"IN", "US", "BR", "KE"}


def test_country_context_localizes_converts_and_governs():
    ws = WorldService()
    ind = ws.for_country("IN")
    us = ws.for_country("US")
    # same base decision, rendered per country
    hi = ind.localized_irrigation("irrigate_today", amount_mm=25)
    en = us.localized_irrigation("irrigate_today", amount_mm=25)
    assert hi["language"] == "hi" and hi["display_unit"] == "mm"
    assert en["language"] == "en" and en["display_unit"] == "inch"
    assert en["display_amount"] == pytest.approx(0.98, abs=0.02)   # 25mm → ~1 inch
    # US temperature display in Fahrenheit
    assert us.to_display_temp(30)[1] == "F" and us.to_display_temp(30)[0] == 86.0
    # arid-zone policy is appended to the Indian advisory
    arid = ind.localized_irrigation("irrigate_today", amount_mm=25, climate_zone="BWh")
    assert any(d["verdict"] == "restrict" for d in arid["policy"])


# ── THE HEADLINE: add a country with CONFIG ONLY, no code change ─────────────

def test_add_new_country_by_config_only(tmp_path):
    # copy the shipped config, then drop in a brand-new pack (Nigeria)
    src = config_dir()
    dst = tmp_path / "config"
    shutil.copytree(src, dst)
    (dst / "packs" / "NG.yaml").write_text(
        "country: {code: NG, name: Nigeria, default_language: en, "
        "languages: [en], currency: NGN, timezone: Africa/Lagos}\n"
        "units: {area: hectare, yield: tonne/hectare, temperature: C, rainfall: mm}\n"
        "climate_zones: [Aw, BSh]\n"
        "crops: [maize, sorghum, cassava, groundnut]\n"
        "price_floors: {maize: 250000}\n"
        "schemes: [{id: NAGS-AP, benefit: 'Input support'}]\n"
        "policies: [{id: n_cap, type: limit, variable: nitrogen_kg_ha, max: 180, "
        "reason: 'National nutrient guidance.'}]\n"
        "regional_knowledge: {prevalent_diseases: {maize: [Maize Streak Virus]}}\n",
        encoding="utf-8")

    ws = WorldService(config_dir=str(dst))               # no code was written
    assert "NG" in ws.countries()
    ng = ws.for_country("NG")
    assert ng.pack.name == "Nigeria" and ng.pack.currency == "NGN"
    # it fully works: currency, policy, knowledge — all from the new file
    assert ng.money(1000000).startswith("₦")
    assert ng.policy.cap_variable("nitrogen_kg_ha", 250) == 180.0
    assert "Maize Streak Virus" in ng.crop_knowledge("maize")["prevalent_diseases"]


def test_bad_pack_is_skipped_not_fatal(tmp_path):
    src = config_dir()
    dst = tmp_path / "config"
    shutil.copytree(src, dst)
    (dst / "packs" / "BAD.yaml").write_text("country: {name: NoCode}\n", encoding="utf-8")
    reg = CountryRegistry(config_dir=str(dst))
    assert "BAD" not in reg.countries() and reg.errors          # skipped + recorded
    assert set(reg.countries()) >= {"IN", "US"}                 # others still load
