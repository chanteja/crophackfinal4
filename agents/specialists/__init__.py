"""The nine specialist agents."""
from agents.specialists.weather_agent import WeatherAgent
from agents.specialists.water_agent import WaterAgent
from agents.specialists.disease_agent import DiseaseAgent
from agents.specialists.market_agent import MarketAgent
from agents.specialists.finance_agent import FinanceAgent
from agents.specialists.risk_agent import RiskAgent
from agents.specialists.scheme_agent import SchemeAgent
from agents.specialists.knowledge_agent import KnowledgeAgent
from agents.specialists.planning_agent import PlanningAgent

ALL_AGENTS = [WeatherAgent, WaterAgent, DiseaseAgent, MarketAgent, FinanceAgent,
              RiskAgent, SchemeAgent, KnowledgeAgent, PlanningAgent]

__all__ = [a.__name__ for a in ALL_AGENTS] + ["ALL_AGENTS"]
