"""Process-wide singletons wired up in the FastAPI lifespan."""

from __future__ import annotations

from app.llm.engine import ReasoningEngine
from app.memory.store import EpisodicMemory
from app.telemetry.source import source

# One episodic memory per data source: the simulator's (seeded) and Live mode's (learned from scratch).
memories: dict[str, EpisodicMemory] = {}
engine: ReasoningEngine | None = None


def get_memory(mode: str | None = None) -> EpisodicMemory:
    mem = memories.get(mode or source.mode)
    assert mem is not None, "episodic memory not initialised"
    return mem


def get_engine() -> ReasoningEngine:
    assert engine is not None, "reasoning engine not initialised"
    return engine
