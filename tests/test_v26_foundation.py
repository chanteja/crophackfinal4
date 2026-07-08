"""
tests/test_v26_foundation.py — V26 Agricultural Foundation Model test suite.

Pure-logic, no DB / no network (numpy only). Proves: one shared encoder learns a
representation predictive across ALL seven domains; adapters read that frozen
embedding (and a NEW domain can be added on it); retrieval works in embedding
space; and the adapters improve continually from online feedback.

Run: pytest tests/test_v26_foundation.py -q
"""

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from foundation.adapters import DomainAdapter
from foundation.encoder import FoundationEncoder
from foundation.model import FoundationModel
from foundation.pretrain import generate_dataset, pretrain
from foundation.retrieval import EmbeddingIndex
from foundation.schema import (DOMAINS, DOMAIN_RANGE, FoundationInput, INPUT_DIM,
                               vectorize)


# ── schema ───────────────────────────────────────────────────────────────────

def test_schema_seven_domains_and_fixed_vector():
    assert DOMAINS == ["disease", "nutrition", "water", "climate", "yield",
                       "market", "soil"]
    assert len(vectorize(FoundationInput())) == INPUT_DIM


# ── encoder / representation learning ────────────────────────────────────────

def test_encoder_learns_multitask_representation():
    rng = np.random.default_rng(0)
    X = rng.uniform(0, 1, (1200, 8))
    Y = np.stack([X[:, 0], np.abs(X[:, 1] - X[:, 2]), 1 - X[:, 3]], 1)
    enc = FoundationEncoder(8, hidden=16, n_tasks=3).fit(X, Y, epochs=120, lr=0.08)
    assert enc.history[-1] < enc.history[0] * 0.2         # loss fell a lot
    pred = enc.predict_tasks(X)
    for t in range(3):
        assert np.corrcoef(pred[:, t], Y[:, t])[0, 1] > 0.9


def test_encoder_serialisation_roundtrip():
    enc = pretrain(n=600, epochs=30)
    enc2 = FoundationEncoder.from_dict(enc.to_dict())
    x = vectorize(FoundationInput(crop="Rice", temp_c=35))
    assert np.allclose(enc.encode([x]), enc2.encode([x]))


# ── pretraining transfers across domains ─────────────────────────────────────

def test_pretrained_shared_representation_predicts_all_domains():
    enc = pretrain(n=2500, epochs=110)
    Xte, Yte, _ = generate_dataset(600, seed=99)
    pred = enc.predict_tasks(Xte)
    for i, d in enumerate(DOMAINS):
        corr = np.corrcoef(pred[:, i], Yte[:, i])[0, 1]
        assert corr > 0.75, f"{d} corr={corr:.2f}"       # one encoder, all domains


# ── adapters ─────────────────────────────────────────────────────────────────

def test_adapter_warm_start_matches_encoder_head():
    enc = pretrain(n=800, epochs=40)
    fm = FoundationModel(enc)
    inp = FoundationInput(crop="Rice", temp_c=37, soil_moisture_pct=40)
    yi = DOMAINS.index("yield")
    enc_yield = enc.predict_tasks([vectorize(inp)])[0][yi]
    adapter_yield = fm.adapters["yield"].predict_one(fm.embed(inp))
    assert abs(enc_yield - adapter_yield) < 1e-6


def test_new_domain_adapter_on_frozen_encoder():
    enc = pretrain(n=1500, epochs=70)
    fm = FoundationModel(enc)
    X, Y, inps = generate_dataset(400, seed=5)
    # a NEW domain not seen in pretraining
    pest = [min(1.0, max(0.0, (i.humidity_pct - 50) / 50)) for i in inps]
    w1_before = enc.W1.copy()
    fm.fit_adapter("pest", inps, pest)
    assert "pest" in fm.adapters
    assert np.allclose(enc.W1, w1_before)                # encoder frozen
    # predicts the new domain with signal
    preds = [fm.predict(i, "pest") for i in inps[:100]]
    corr = np.corrcoef(preds, pest[:100])[0, 1]
    assert corr > 0.8


def test_predictions_are_clamped_to_domain_ranges():
    enc = pretrain(n=800, epochs=40)
    fm = FoundationModel(enc)
    for inp in (FoundationInput(temp_c=45, soil_moisture_pct=5),
                FoundationInput(temp_c=18, soil_moisture_pct=95)):
        for d, v in fm.predict_all(inp).items():
            lo, hi = DOMAIN_RANGE[d]
            assert lo - 1e-9 <= v <= hi + 1e-9


# ── retrieval ────────────────────────────────────────────────────────────────

def test_embedding_retrieval_and_outcome_prior():
    enc = pretrain(n=800, epochs=40)
    fm = FoundationModel(enc)
    for i in range(30):
        inp = FoundationInput(crop="Rice", soil_moisture_pct=30 + i * 2)
        fm.observe(f"f{i}", inp, {"yield": 0.4 + i * 0.015})
    q = FoundationInput(crop="Rice", soil_moisture_pct=35)
    neigh = fm.retrieve(q, k=5)
    assert len(neigh) == 5 and neigh[0]["similarity"] >= neigh[-1]["similarity"]
    aug = fm.predict_augmented(q, "yield")
    assert aug["retrieved"] is not None
    assert min(aug["model"], aug["retrieved"]) - 1e-6 <= aug["prediction"] \
        <= max(aug["model"], aug["retrieved"]) + 1e-6


# ── continual improvement ────────────────────────────────────────────────────

def test_continual_improvement_reduces_error():
    enc = pretrain(n=1200, epochs=60)
    fm = FoundationModel(enc)
    _, _, inps = generate_dataset(500, seed=5)
    fm.register_adapter("pest")                          # cold adapter (w=0)
    rng = np.random.default_rng(0)
    errs = []
    for t in range(400):
        i = inps[rng.integers(len(inps))]
        truth = min(1.0, max(0.0, (i.humidity_pct - 50) / 50))
        errs.append(fm.observe(f"k{t}", i, {"pest": truth})["pest"])
    assert np.mean(errs[-50:]) < np.mean(errs[:50]) * 0.6   # clearly improved
    assert fm.rolling_error("pest") is not None


def test_frozen_encoder_no_cross_domain_interference():
    enc = pretrain(n=1000, epochs=50)
    fm = FoundationModel(enc)
    inp = FoundationInput(crop="Rice", temp_c=35, soil_moisture_pct=45)
    yield_before = fm.predict(inp, "yield")
    # heavily update the disease adapter online
    _, _, inps = generate_dataset(200, seed=3)
    for i in inps:
        fm.observe("x", i, {"disease": 0.9})
    # yield prediction is unchanged — adapters are independent
    assert fm.predict(inp, "yield") == pytest.approx(yield_before, abs=1e-9)


# ── model surface ────────────────────────────────────────────────────────────

def test_model_info_and_predict_all_shape():
    enc = pretrain(n=600, epochs=30)
    fm = FoundationModel(enc)
    preds = fm.predict_all(FoundationInput())
    assert set(preds.keys()) == set(DOMAINS)
    info = fm.info()
    assert info["embedding_dim"] == enc.H and info["input_dim"] == INPUT_DIM
