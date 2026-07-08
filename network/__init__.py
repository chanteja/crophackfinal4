"""
network/ — CropDoctor Network Intelligence Layer (V28).

Turns a platform of individual farmers into a *collective intelligence*: every
farmer's anonymized signal improves regional intelligence that flows back to
everyone. The more farmers, the sharper the outbreak alerts, the crop
intelligence, and the peer recommendations — a genuine data network effect.

Components:
    privacy.py        spatial cloaking, anonymized tokens, k-anonymity, DP noise
    contributions.py  the no-PII contribution record
    aggregation.py    privacy-preserving spatial-temporal aggregation
    crop_intel.py     regional crop intelligence
    outbreak.py       regional outbreak detection (spatial-temporal spikes)
    propagation.py    disease propagation prediction (spatial diffusion)
    collaborative.py  collaborative (peer-outcome) recommendations
    diffusion.py      knowledge diffusion across a region graph
    repository.py     storage protocol + in-memory backend
    service.py        NetworkIntelligence composition root

Privacy is structural, not optional: contributions are stripped of identity and
coarsened in space on the way in; aggregates are released only above a
k-anonymity threshold and with differential-privacy noise. No individual farmer
is ever identifiable from the network layer.
"""

__version__ = "28.0.0"
