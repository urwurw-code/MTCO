"""Common interfaces for live memory adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod

from mtco.core.models import HardwareSnapshot, LiveMemorySnapshot


class LiveMemoryAdapter(ABC):
    name: str = "base"
    source: str = "Unavailable"

    @abstractmethod
    def read(self, hardware: HardwareSnapshot, configured_mts: int | None = None) -> LiveMemorySnapshot:
        """Return a snapshot whose values come from this adapter's source."""
