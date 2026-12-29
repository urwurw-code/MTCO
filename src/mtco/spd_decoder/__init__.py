"""SPD dump decoding for DDR3, DDR4 and DDR5 (JEDEC base + XMP/EXPO)."""

from mtco.spd_decoder.decoder import SpdDecodeError, decode_spd, detect_spd_type
from mtco.spd_decoder.models import SpdModule, SpdProfile

__all__ = ["SpdDecodeError", "SpdModule", "SpdProfile", "decode_spd", "detect_spd_type"]
