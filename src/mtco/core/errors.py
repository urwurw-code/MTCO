"""Domain exceptions."""


class MtcoError(Exception):
    """Base class for expected, user-reportable errors."""


class HardwareProbeError(MtcoError):
    """A hardware data source failed or is unavailable."""


class DriverUnavailableError(HardwareProbeError):
    """The optional PawnIO driver/library is missing or inaccessible."""


class SpdReadError(MtcoError):
    """SPD could not be read or validated."""


class SpdReadErrorWithData(SpdReadError):
    """SPD bytes were read, but validation/decoding failed.

    The raw bytes are preserved so the user can archive a dump even when the
    decoder or CRC check rejects it.
    """

    def __init__(self, message: str, raw: bytes = b"") -> None:
        super().__init__(message)
        self.raw = bytes(raw)


class SpdDecodeError(MtcoError):
    """An SPD dump is malformed or unsupported."""


class TimingValidationError(MtcoError):
    """Timings are structurally invalid for the selected DDR generation."""


class ProfileError(MtcoError):
    """A saved/imported profile is invalid."""


class DataDirectoryError(MtcoError):
    """No writable location for the application's data could be found."""


class BackupError(MtcoError):
    """A database backup could not be created or validated."""


class RestoreError(MtcoError):
    """A pending database restore could not be validated or applied."""
