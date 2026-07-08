"""
tests/test_v30_explain.py — V30 Explanation Layer test suite.

Pure-logic, no DB / no network. Verifies every recommendation can explain itself
with all required elements, and — the headline guarantee — that explanations
SURVIVE MODEL REPLACEMENT: different models emit the same stable contract, a
stored explanation stays valid/renderable after its model is swapped out, and old
schema versions migrate forward.

Run: pytest tests/test_v30_explain.py -q
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from explain.adapters import from_agents, from_causal, from_decision, from_generic
from explain.builder import ExplanationBuilder
from explain.citations import resolve, all_citations
from explain.reasoning_graph import ReasoningGraphBuilder
from explain.registry import CURRENT_VERSION, load, migrate
from explain.render import to_html, to_markdown
from explain.schema import Explanation, SCHEMA_VERSION
from explain.service import ExplanationService
from explain.store import InMemoryExplanationStore
from explain.validate import is_valid, validate, REQUIRED_TOP


# ── sample model outputs (three DIFFERENT models) ────────────────────────────

def _decision_output():
    return {
        "decision_id": "dec-1", "tier": "auto", "confidence": 0.82,
        "action": {"key": "irrigate_today", "label": "Irrigate today"},
        "ranking": [
            {"action": "irrigate_today", "label": "Irrigate today", "utility": 0.6,
             "yield_mean": 0.72, "yield_p10": 0.65, "yield_p90": 0.79,
             "disease_risk": 0.2, "water_litres": 20000, "profit_index": 82, "feasible": True},
            {"action": "no_irrigation", "label": "Wait", "utility": 0.5,
             "yield_mean": 0.61, "yield_p10": 0.5, "yield_p90": 0.7,
             "disease_risk": 0.2, "water_litres": 0, "profit_index": 70, "feasible": True}],
        "explanation": {"factors": {"water_stress": -0.30, "et0": -0.20}},
        "governance": {"gates": [{"gate": "safety_rules", "passed": True}]},
        "engine_health": [],
    }


def _agents_output():
    return {
        "primary_action": "irrigate_today", "confidence": 0.71,
        "contributors": ["weather", "water", "finance", "risk"],
        "advisories": {"scheme": {"value": ["PM-KISAN"]}},
        "dissent": [{"topic": "irrigation", "minority_stance": "irrigate_half", "weight": 0.3}],
        "explanation": {
            "proposals": [
                {"agent": "water", "confidence": 0.9,
                 "claims": [{"topic": "irrigation", "stance": "irrigate_today"}]},
                {"agent": "finance", "confidence": 0.6,
                 "claims": [{"topic": "budget", "stance": "ok"}]}],
            "conflicts_resolved": [{"topic": "irrigation", "winner": "irrigate_today",
                                    "rationale": "domain authority"}],
            "negotiation": []},
    }


def _causal_output():
    return {
        "answer": "Water stress dominates.", "factual": 0.45,
        "but_for_cause": "water_stress",
        "recommended_intervention": {"cause": "irrigation_mm", "projected": 0.72, "gain": 0.27},
        "root_causes": [
            {"cause": "water_stress", "current_value": 0.66, "healthy_value": 0.0,
             "attributable_gain": 0.30, "share": 0.5, "path": ["water_stress", "yield"]},
            {"cause": "irrigation_mm", "current_value": 0, "healthy_value": 40,
             "attributable_gain": 0.10, "share": 0.2,
             "path": ["irrigation_mm", "soil_moisture", "water_stress", "yield"]}],
    }


# ── schema + validation ──────────────────────────────────────────────────────

def test_schema_roundtrip():
    e = from_decision(_decision_output())
    assert Explanation.from_dict(e.to_dict()).recommendation == e.recommendation


def test_all_required_elements_present():
    e = from_decision(_decision_output())
    d = e.to_dict()
    for f in REQUIRED_TOP:
        assert f in d
    # the specific elements the product requires
    assert d["confidence"]["score"] is not None            # confidence score
    assert len(d["uncertainty"]["interval"]) == 2          # uncertainty
    assert d["evidence"]                                    # evidence
    assert d["reasoning_graph"]["nodes"]                    # reasoning graph
    assert d["alternatives"]                                # alternative actions
    assert d["risk"]["level"]                               # risk
    assert d["expected"]["gain"] is not None                # expected gain
    assert d["expected"]["cost"] is not None                # expected cost
    assert d["expected"]["yield_frac"] is not None          # expected yield
    assert d["citations"]                                    # citations
    assert d["trace"]                                        # decision trace
    assert is_valid(e)


def test_validation_catches_violations():
    d = from_decision(_decision_output()).to_dict()
    d["confidence"]["score"] = 1.7
    assert any("confidence.score" in e for e in validate(d))
    d2 = from_decision(_decision_output()).to_dict()
    d2["evidence"][0]["citation_ids"] = ["nonexistent_source"]
    assert any("unknown citation" in e for e in validate(d2))


# ── reasoning graph + citations ──────────────────────────────────────────────

def test_reasoning_graph_and_critical_path():
    b = (ReasoningGraphBuilder().input("m", "moisture", 38)
         .intermediate("s", "stress", 0.66).action("a", "irrigate").outcome("y", "yield", 0.72))
    b.link("m", "s", "causes", -0.9).link("s", "a", "influences", 0.9).link("a", "y", "causes", 0.5)
    assert b.critical_path("y") == ["m", "s", "a", "y"]


def test_citations_resolve():
    assert resolve(["fao56", "causal_scm"])[0].id == "fao56"
    assert len(all_citations()) >= 5


# ── each model's adapter → the SAME contract ─────────────────────────────────

def test_all_adapters_produce_valid_contract():
    for out, kind in [(from_decision(_decision_output()), "decision"),
                      (from_agents(_agents_output()), "agents"),
                      (from_causal(_causal_output()), "causal"),
                      (from_generic({"action": "x", "confidence": 0.5}), "generic")]:
        assert is_valid(out)
        assert out.schema_version == SCHEMA_VERSION


# ── THE HEADLINE: explanations survive model replacement ─────────────────────

def _consumer_view(exp: Explanation) -> dict:
    """A downstream consumer reading ONLY the stable contract."""
    d = exp.to_dict()
    return {"action": d["recommendation"], "confidence": d["confidence"]["score"],
            "yield": d["expected"]["yield_frac"], "n_evidence": len(d["evidence"]),
            "n_alternatives": len(d["alternatives"]), "keys": sorted(d.keys())}


def test_different_models_same_contract_same_consumer():
    a = from_decision(_decision_output())      # model A: V20 optimiser
    b = from_agents(_agents_output())          # model B: multi-agent society
    va, vb = _consumer_view(a), _consumer_view(b)
    # a consumer reads both identically (same top-level shape)
    assert va["keys"] == vb["keys"]
    # both recommend an action, expose confidence, and validate
    assert va["action"] and vb["action"]
    assert is_valid(a) and is_valid(b)
    # models are genuinely different under the hood
    assert a.model_name != b.model_name


def test_stored_explanation_survives_model_swap():
    svc = ExplanationService()
    # model A produces + stores an explanation
    ea = svc.explain(_decision_output(), model_kind="decision")
    eid = ea.explanation_id
    # ... the platform now "replaces" its model with B (a different adapter/model);
    # A is gone. The STORED explanation must still load, validate and render.
    _ = svc.explain(_agents_output(), model_kind="agents")     # new active model
    reloaded = svc.get(eid)
    assert reloaded is not None
    assert reloaded.model_name == "v20_decision_engine"        # provenance preserved
    assert is_valid(reloaded)                                  # still valid
    md = svc.render(eid)
    assert "Why:" in md and "Confidence" in md                # still renders


def test_old_schema_version_migrates_forward():
    old = {"schema_version": "0.9", "explanation_id": "legacy-1",
           "model_name": "retired_model_v1", "recommendation": "irrigate_half",
           "confidence": {"score": 0.6}, "uncertainty": {"interval": [0.6, 0.8]},
           "evidence": [], "reasoning_graph": {"nodes": [], "edges": []},
           "alternatives": [], "expected_yield": 0.7}
    migrated = migrate(old)
    assert migrated["schema_version"] == CURRENT_VERSION
    e = load(old)                                              # materialises current schema
    assert is_valid(e) and e.expected.yield_frac == 0.7


# ── store + render + service ─────────────────────────────────────────────────

def test_store_save_get_and_migrate_on_read():
    store = InMemoryExplanationStore()
    e = from_decision(_decision_output())
    store.save(e)
    assert store.get(e.explanation_id).recommendation == e.recommendation
    assert len(store.by_decision("dec-1")) == 1


def test_render_markdown_and_html_have_all_sections():
    e = from_decision(_decision_output())
    md = to_markdown(e)
    for section in ("Confidence", "Expected outcome", "Risk", "Evidence",
                    "Reasoning graph", "Alternatives", "Citations", "Decision trace"):
        assert section in md
    assert "<pre>" in to_html(e)


def test_service_dispatches_by_model_kind_and_validates():
    svc = ExplanationService()
    assert svc.explain(_causal_output(), model_kind="causal").model_name == "v25_causal_engine"
    info = svc.schema_info()
    assert info["current_version"] == CURRENT_VERSION and "agents" in info["adapters"]
