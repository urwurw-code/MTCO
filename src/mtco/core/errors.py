"""Domain exceptions."""


class MtcoError(Exception):
    """Base class for expected, user-reportable errors."""


class HardwareProbeError(MtcoError):
    """A hardware data source failed or is unavailable."""


class DriverUnavailableError(HardwareProbeError):
    """The optional PawnIO driver/library is missing or inaccessible."""


class SpdReadError(MtcoError):
    """SPD could not be read or validated."""


class SpdDecodeError(MtcoError):
    """An SPD dump is malformed or unsupported."""


class TimingValidationError(MtcoError):
    """Timings are structurally invalid for the selected DDR generation."""


class ProfileError(MtcoError):
    """A saved/imported profile is invalid."""


class DataDirectoryError(MtcoError):
    """No writable location for the application's data could be found."""
