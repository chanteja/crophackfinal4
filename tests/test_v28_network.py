"""
tests/test_v28_network.py — V28 Network Intelligence test suite.

Pure-logic, no DB / no network. Proves the collective-intelligence flywheel and
its privacy guarantees: anonymization + spatial cloaking, k-anonymity
suppression, differential-privacy noise, regional outbreak detection, disease
propagation prediction, collaborative recommendations, knowledge diffusion, and
that intelligence sharpens as more farmers join.

Run: pytest tests/test_v28_network.py -q
"""

import random
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from network.aggregation import Aggregator
from network.collaborative import CollaborativeRecommender
from network.contributions import SignalType, make_contribution
from network.crop_intel import RegionalCropIntelligence
from network.diffusion import KnowledgeDiffusion
from network.outbreak import OutbreakDetector
from network.privacy import (anon_token, geocell, cell_neighbors, haversine_km,
                             release_count, release_mean)
from network.propagation import DiseasePropagation
from network.repository import InMemoryNetworkRepo, NetworkRepo
from network.service import NetworkIntelligence

NOW = 1_760_000_000.0
DAY = 86400.0


def _fill(net, n, lat, lng, crop, signal, *, value=None, payload=None, ts=None):
    for i in range(n):
        net.contribute(f"{crop}-{signal}-{i}", lat, lng, crop, signal,
                       value=value, payload=payload, ts=ts)


# ── privacy ──────────────────────────────────────────────────────────────────

def test_anonymization_and_spatial_cloaking():
    t = anon_token("farmer-42")
    assert t == anon_token("farmer-42")            # stable
    assert "farmer-42" not in t and len(t) == 16   # irreversible pseudonym
    # nearby coordinates collapse to the same coarse cell
    assert geocell(17.31, 78.41) == geocell(17.33, 78.43)
    assert len(cell_neighbors(geocell(17.3, 78.4))) == 8


def test_contribution_carries_no_identity():
    c = make_contribution("farmer-99", 17.3, 78.4, "rice", SignalType.STRESS, value=0.5)
    blob = str(c.to_dict())
    assert "farmer-99" not in blob                 # id gone
    assert c.cell == geocell(17.3, 78.4)           # only coarse cell


def test_k_anonymity_suppresses_small_groups():
    r = random.Random(0)
    assert release_count(10, 3, k=5, rng=r).suppressed          # below k
    assert not release_count(10, 8, k=5, rng=r).suppressed       # at/above k


def test_differential_privacy_adds_noise():
    r = random.Random(1)
    outs = [release_count(10, 8, rng=random.Random(s)).value for s in range(30)]
    assert len(set(outs)) > 1                       # not deterministic → noised
    assert abs(sum(outs) / len(outs) - 10) < 2      # unbiased-ish


def test_repo_satisfies_protocol():
    assert isinstance(InMemoryNetworkRepo(), NetworkRepo)


# ── aggregation + crop intelligence ──────────────────────────────────────────

def test_aggregation_respects_k_anonymity():
    net = NetworkIntelligence(rng=random.Random(0))
    _fill(net, 3, 20.0, 80.0, "wheat", SignalType.STRESS, value=0.5)   # below k
    rep = net.crop_intel.report(geocell(20.0, 80.0), "wheat")
    assert not rep["sufficient_data"] and rep["mean_stress"] is None
    _fill(net, 6, 21.0, 81.0, "wheat", SignalType.STRESS, value=0.5)   # above k
    rep2 = net.crop_intel.report(geocell(21.0, 81.0), "wheat")
    assert rep2["sufficient_data"] and rep2["mean_stress"] is not None


def test_regional_crop_intelligence_reports_diseases():
    net = NetworkIntelligence(rng=random.Random(0))
    _fill(net, 8, 17.3, 78.4, "rice", SignalType.STRESS, value=0.4)
    for i in range(6):
        net.report_disease(f"d{i}", 17.3, 78.4, "rice", "Blast", 0.6)
    rep = net.crop_intel.report(geocell(17.3, 78.4), "rice")
    assert "Blast" in rep["circulating_diseases"]


# ── outbreak detection ───────────────────────────────────────────────────────

def test_outbreak_detected_on_spike_above_baseline():
    net = NetworkIntelligence()
    # sparse baseline, then a recent spike of the same disease in one cell
    for i in range(2):
        net.report_disease(f"b{i}", 17.3, 78.4, "rice", "Blast", 0.4, ts=NOW - 20 * DAY)
    for i in range(7):
        net.report_disease(f"r{i}", 17.3, 78.4, "rice", "Blast", 0.7, ts=NOW - 2 * DAY)
    events = net.outbreak.detect(crop="rice", now=NOW)
    assert len(events) == 1
    e = events[0]
    assert e.disease == "Blast" and e.n_reports == 7 and e.rate > e.baseline
    assert e.confidence > 0.5


def test_outbreak_not_declared_below_k():
    net = NetworkIntelligence()
    for i in range(3):                              # only 3 reporters (< k=5)
        net.report_disease(f"x{i}", 17.3, 78.4, "rice", "Blast", 0.6, ts=NOW - 2 * DAY)
    assert net.outbreak.detect(crop="rice", now=NOW) == []


# ── propagation prediction ───────────────────────────────────────────────────

def test_propagation_predicts_neighbor_risk_decaying_with_distance():
    net = NetworkIntelligence()
    for i in range(7):
        net.report_disease(f"r{i}", 17.3, 78.4, "rice", "Blast", 0.8, ts=NOW - 2 * DAY)
    _fill(net, 6, 17.55, 78.65, "rice", SignalType.STRESS, value=0.3)   # susceptible neighbor
    e = net.outbreak.detect(crop="rice", now=NOW)[0]
    preds = net.propagation.predict(e, weather_by_cell={
        geocell(17.55, 78.65): {"humidity_pct": 90, "temp_c": 26, "rain_prob_pct": 80}})
    assert preds
    # nearer cells carry more risk than far ones
    assert preds[0].risk >= preds[-1].risk
    assert all(0 <= p.risk <= 1 and p.eta_days > 0 for p in preds)


# ── collaborative recommendations ────────────────────────────────────────────

def test_collaborative_recommends_best_peer_action():
    net = NetworkIntelligence(rng=random.Random(0))
    for i in range(6):
        net.report_action_outcome(f"g{i}", 17.3, 78.4, "rice", "irrigate_today", 0.85)
    for i in range(5):
        net.report_action_outcome(f"h{i}", 17.3, 78.4, "rice", "no_irrigation", 0.30)
    rec = net.collab.recommend(geocell(17.3, 78.4), "rice")
    assert rec["best_action"] == "irrigate_today"
    assert all(r["peer_count"] >= 5 for r in rec["recommendations"])   # k-anon


def test_collaborative_widens_to_region_when_local_sparse():
    net = NetworkIntelligence(rng=random.Random(0))
    # spread 6 peers across neighbours of the query cell (none in the cell itself)
    cell = geocell(17.3, 78.4)
    for i, nb in enumerate(cell_neighbors(cell)[:6]):
        la, lo = (float(x) + 0.1 for x in nb.split(":"))
        net.report_action_outcome(f"n{i}", la, lo, "rice", "irrigate_half", 0.7)
    rec = net.collab.recommend(cell, "rice")
    assert rec["scope"] == "region" and rec["best_action"] == "irrigate_half"


# ── knowledge diffusion ──────────────────────────────────────────────────────

def test_practice_diffuses_to_neighbors_when_validated():
    net = NetworkIntelligence()
    for i in range(6):
        net.contribute(f"p{i}", 17.3, 78.4, "rice", SignalType.PRACTICE,
                       payload={"practice": "early_drainage", "worked": i < 5})
    items = net.diffusion.diffuse_practices(crop="rice")
    assert items and items[0].topic == "practice:early_drainage"
    # a neighbouring cell inherits the validated practice
    nb = cell_neighbors(geocell(17.3, 78.4))[0]
    la, lo = (float(x) + 0.1 for x in nb.split(":"))
    inherited = net.diffusion.knowledge_for(geocell(la, lo))
    assert any(k["topic"] == "practice:early_drainage" for k in inherited)


def test_outbreak_alert_diffuses_to_at_risk_cells():
    net = NetworkIntelligence()
    for i in range(7):
        net.report_disease(f"r{i}", 17.3, 78.4, "rice", "Blast", 0.8, ts=NOW - 2 * DAY)
    _fill(net, 6, 17.55, 78.65, "rice", SignalType.STRESS, value=0.3)
    res = net.detect_outbreaks("rice", now=NOW)
    assert res["alerts_diffused"]
    # the at-risk neighbour now carries an inbound Blast alert
    inherited = net.diffusion.knowledge_for(geocell(17.55, 78.65))
    assert any(k["topic"] == "alert:Blast" for k in inherited)


# ── the network effect: more farmers → sharper intelligence ──────────────────

def test_every_farmer_improves_the_platform():
    net = NetworkIntelligence(rng=random.Random(0))
    cell = geocell(17.3, 78.4)
    # with 2 farmers the region is suppressed (privacy) → no usable intelligence
    _fill(net, 2, 17.3, 78.4, "rice", SignalType.STRESS, value=0.4)
    before = net.crop_intel.report(cell, "rice")
    assert not before["sufficient_data"]
    # more farmers join and report outcomes → intelligence unlocks for everyone
    _fill(net, 6, 17.3, 78.4, "rice", SignalType.STRESS, value=0.45)
    for i in range(6):
        net.report_action_outcome(f"o{i}", 17.3, 78.4, "rice", "irrigate_today", 0.8)
    after = net.crop_intel.report(cell, "rice")
    assert after["sufficient_data"] and after["active_farmers"] > before["active_farmers"]
    assert net.collab.recommend(cell, "rice")["best_action"] == "irrigate_today"
    stats = net.network_stats()
    assert stats["contributors"] >= 8 and stats["cells_covered"] >= 1
