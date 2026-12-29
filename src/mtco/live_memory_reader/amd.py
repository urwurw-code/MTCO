"""AMD live memory adapter placeholder with honest capability reporting.

Reading AMD UMC timing registers is platform/AGESA-specific and requires a
tested per-family register map.  This build intentionally does not guess
those registers: it reports the limitation and leaves SMBIOS clocks as the
only automatic source.  The class exists so an AMD adapter can be added
without changing the service or GUI.
"""

from __future__ import annotations

from mtco.core.errors import HardwareProbeError
from mtco.core.models import HardwareSnapshot, LiveMemorySnapshot
from mtco.live_memory_reader.base import LiveMemoryAdapter


class AmdUmcAdapter(LiveMemoryAdapter):
    name = "amd-umc"
    source = "Unavailable (AMD UMC register map not implemented in this build)"

    def read(self, hardware: HardwareSnapshot, configured_mts: int | None = None) -> LiveMemorySnapshot:
        raise HardwareProbeError(
            "AMD-адаптер live-таймингов пока не реализован: карта регистров UMC зависит от семейства CPU и AGESA, "
            "а проверенного набора для неё в этой сборке нет. Доступны частота/режим из SMBIOS, SPD, FCLK/UCLK — "
            "только как рекомендация калькулятора. Тайминги не подставляются предположительно."
        )
