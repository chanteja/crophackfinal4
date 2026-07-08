"""
causal/ — CropDoctor Causal Reasoning Engine (V25).

Upgrades the platform from *predictive* AI ("moisture will be 40%, yield ~0.7")
to *causal* AI ("yield is low BECAUSE water stress, caused by low soil moisture,
caused by insufficient irrigation; irrigating +30mm would raise yield by 0.12").

Built on a Structural Causal Model (Pearl's ladder of causation):

    rung 1  seeing        p(y | x)              — the predictive engines (V20–V24)
    rung 2  doing         p(y | do(x))          — Intervention Analysis
    rung 3  imagining     p(y_x | x', y')       — Counterfactual Reasoning

Components:
    graph.py          the Cause Graph (DAG) — structure, paths, d-separation
    scm.py            additive-noise SCM — sample · do() · abduction · counterfactual
    scm_agri.py       the concrete agronomic SCM, grounded in intelligence.physics
    intervention.py   Intervention Analysis (do-comparisons, dose-response)
    counterfactual.py Counterfactual Reasoning (abduction→action→prediction)
    effects.py        Treatment Effect Estimation (ATE/CATE; SCM + backdoor)
    rootcause.py      Root Cause Analysis (counterfactual attribution)
    queries.py        Why? / What caused this? / What if …?
    service.py        CausalEngine composition root

Pure logic, dependency-light, unit-testable with zero infrastructure; reuses the
physics engine for structural equations and (optionally) agrilearn outcome data
for data-driven effect estimation. Additive — no existing API changes.
"""

__version__ = "25.0.0"
