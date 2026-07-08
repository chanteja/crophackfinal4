# ROADMAP — CropDoctor Decision Intelligence Platform

## Now shipped (V20)
State estimation, uncertainty quantification, Bayesian disease belief,
Monte Carlo simulation, multi-objective optimization, governed decisions,
exact explanations, outcome tracking, isotonic recalibration, reliability
envelopes with fallback chains and circuit breakers.

## Q3 2026 — Data credibility (Gap #3: "Weak Data Layer")
- **IMD forecast integration** as primary weather source; OWM demoted to
  fallback level 2 (chain: IMD → OWM → DB cache → climatology).
- **NASA POWER daily rain volume** — replaces the rain_prob→mm heuristic in
  `pipeline.py` (flagged in TECH_DEBT).
- **Sentinel-2 NDVI** via Google Earth Engine: a direct crop-stress
  observation feeding the existing Kalman fusion (`Source.SENTINEL_NDVI` +
  trust weight; no estimation changes needed).
- **CGWB groundwater levels** as an irrigation constraint
  (`Constraints.max_water_litres` from aquifer stress class).

## Q4 2026 — Learning loop at scale (Phase 10 maturity)
- Activate isotonic recalibration in the live path once ≥30 district-level
  outcomes exist (plumbing already present in `learning.py`).
- Per-region `UtilityWeights` calibration from outcome regret analysis.
- Source-trust auto-updates wired from `outcome_records` error attribution.
- Regression-test harness: replay stored decisions against new model versions;
  block deploys on Brier degradation (>0.02 absolute).

## Q1 2027 — Reach + trust
- **KVK / Rythu Seva Kendra referral workflow**: every "abstain" and "review"
  decision generates a structured referral packet (state snapshot + evidence)
  — turns the governance layer's humility into a government-integration moat.
- Multilingual explanation rendering through existing `translation_service`
  (structured `explanation.factors` → Telugu/Hindi templates for IVR).
- Farmer-facing "why" over IVR: 15-second voice summary of top-2 factors.

## Q2 2027 — Research-grade extensions
- Replace scalar Kalman with a full state-space filter (soil moisture +
  stress as a joint 2D state; weekly EnKF over NDVI + weather).
- Causal decision graph: structural model weather→moisture→stress→yield
  enabling counterfactual "what if I had irrigated 3 days ago" queries.
- RL policy layer (offline, conservative): learn irrigation timing policies
  from the outcome ledger; deploy only behind the review tier.

## Explicit non-goals
- No new LLM dependencies in the decision path — the decision core stays
  deterministic, auditable, and stdlib-only.
- No blockchain; the append-only `decision_records` table with timestamps is
  the audit ledger. Hash-chaining (NEXUS-style sealing) is a cheap optional
  upgrade if B2B customers demand tamper evidence.
