"""
network/contributions.py — the anonymized contribution.

A Contribution is what a farmer gives to the network — stripped of identity and
coarsened in space at creation time. It carries only an anonymized token, a grid
cell, a crop, a signal type and a small payload. There is no way back to the
individual: this record IS the privacy boundary.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from network.privacy import anon_token, geocell


class SignalType(str, Enum):
    DISEASE_REPORT = "disease_report"   # payload: {disease, severity}
    STRESS = "stress"                   # value: crop_stress 0..1
    YIELD = "yield"                     # value: yield_frac 0..1
    ACTION_OUTCOME = "action_outcome"   # payload: {action, reward}
    PRACTICE = "practice"               # payload: {practice, worked: bool}


@dataclass
class Contribution:
    token: str                          # anonymized contributor pseudonym
    cell: str                           # coarse grid cell (spatial cloaking)
    crop: str
    signal_type: SignalType
    value: Optional[float] = None
    payload: dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def to_dict(self) -> dict[str, Any]:
        d = self.__dict__.copy()
        d["signal_type"] = self.signal_type.value
        return d


def make_contribution(farmer_id: str, lat: float, lng: float, crop: str,
                      signal_type: SignalType, *, value: Optional[float] = None,
                      payload: Optional[dict] = None,
                      ts: Optional[float] = None) -> Contribution:
    """Anonymize identity + cloak location at the moment of contribution."""
    return Contribution(
        token=anon_token(farmer_id), cell=geocell(lat, lng), crop=crop,
        signal_type=signal_type, value=value, payload=payload or {},
        ts=ts if ts is not None else time.time())
