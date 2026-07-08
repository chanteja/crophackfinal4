"""
explain/citations.py — canonical source registry (stable citation IDs).

Every factual/mechanistic claim in an explanation can point at a citation by a
STABLE id (e.g. ``fao56``). The id and its meaning never change, so a citation
attached by an old model still resolves after that model is replaced — the
reference is to the science, not the model. New sources are added here.
"""

from __future__ import annotations

from typing import Optional

from explain.schema import Citation

_SOURCES: dict[str, Citation] = {
    "fao56": Citation("fao56", "FAO-56: Crop Evapotranspiration (Hargreaves ET0)",
                      "FAO Irrigation & Drainage Paper 56", "reference",
                      "https://www.fao.org/3/x0490e/x0490e00.htm"),
    "fao33": Citation("fao33", "FAO-33: Yield Response to Water (Ky)",
                      "FAO Irrigation & Drainage Paper 33", "reference"),
    "water_balance": Citation("water_balance", "Root-zone soil water balance model",
                              "intelligence.physics", "model"),
    "causal_scm": Citation("causal_scm", "Structural Causal Model (agronomic)",
                           "causal.scm_agri", "model"),
    "kg_learned": Citation("kg_learned", "Learned agricultural knowledge graph",
                           "agrilearn.knowledge_graph", "model"),
    "plantvillage": Citation("plantvillage", "PlantVillage disease dataset",
                             "PlantVillage / ONNX classifier", "dataset"),
    "regional_network": Citation("regional_network", "Regional network intelligence (anonymized)",
                                 "network.aggregation", "dataset"),
    "icar": Citation("icar", "ICAR crop advisory guidelines",
                     "Indian Council of Agricultural Research", "reference"),
    "field_trial": Citation("field_trial", "Validated field-trial evidence",
                            "validation.field_trial", "dataset"),
    "policy": Citation("policy", "Jurisdiction policy / regulation",
                       "world.policy_engine", "regulation"),
}


def get(citation_id: str) -> Optional[Citation]:
    return _SOURCES.get(citation_id)


def resolve(ids: list[str]) -> list[Citation]:
    return [_SOURCES[i] for i in ids if i in _SOURCES]


def all_citations() -> list[Citation]:
    return list(_SOURCES.values())


def register(citation: Citation) -> None:
    _SOURCES[citation.id] = citation
