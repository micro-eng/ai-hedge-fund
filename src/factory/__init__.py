"""Alpha Factory: staged research-to-live pipeline with hard kill gates.

This package does not print money. It enforces a sequence of evidence
gates so the existing educational hedge-fund demo cannot be mistaken
for a live trading system. Later stages stay blocked until earlier
stages produce passing evidence.
"""

from src.factory.config import FACTORY_CHARTER, STAGE_SPECS, GateStatus

__all__ = [
    "FACTORY_CHARTER",
    "STAGE_SPECS",
    "GateStatus",
]
