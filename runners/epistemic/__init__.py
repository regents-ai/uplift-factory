"""Epistemic Search & Idea-Basin-Exit apparatus backed by UpliftFactory.Epistemic."""

from .backend import EpistemicBackend, EpistemicContract, EpistemicError
from .colab_orchestrator import EpistemicColabOrchestrator
from .engines import (
    BasinExitEngine,
    BlindReviewRouter,
    ColabBurnAllocator,
    ControlEvolutionProbe,
    SaturationMonitor,
)

__all__ = [
    "BasinExitEngine",
    "BlindReviewRouter",
    "ColabBurnAllocator",
    "ControlEvolutionProbe",
    "EpistemicBackend",
    "EpistemicColabOrchestrator",
    "EpistemicContract",
    "EpistemicError",
    "SaturationMonitor",
]
