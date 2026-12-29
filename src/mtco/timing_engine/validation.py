"""Structural and applicability validation of timing sets."""

from __future__ import annotations

from typing import Any

from mtco.core.models import MemoryType
from mtco.timing_engine.definitions import TIMING_BY_KEY, applicable_keys
from mtco.timing_engine.tables import valid_frequency_range

COMMAND_RATES = {"1N", "2N", "3N", "N:1"}


def validate_timings(memory_type: MemoryType | str, frequency_mts: int, timings: dict[str, Any]) -> list[str]:
    """Return human-readable problems; an empty list means structurally valid."""
    mtype = MemoryType.parse(memory_type)
    errors: list[str] = []
    if mtype is MemoryType.UNKNOWN:
        return ["Тип памяти не распознан."]
    low, high = valid_frequency_range(mtype)
    try:
        freq = int(frequency_mts)
    except (TypeError, ValueError):
        return ["Частота памяти должна быть целым числом."]
    if not low <= freq <= high:
        errors.append(f"Частота {freq} MT/s вне поддерживаемого диапазона для {mtype.value}: {low}–{high} MT/s.")
    allowed = set(applicable_keys(mtype))
    for key, value in timings.items():
        if key not in TIMING_BY_KEY:
            errors.append(f"Неизвестный параметр: {key}.")
            continue
        if key not in allowed:
            errors.append(f"{key} не применим к {mtype.value} и не должен отображаться/сохраняться в профиле.")
        if key == "CommandRate":
            if str(value) not in COMMAND_RATES:
                errors.append(f"CommandRate={value!r} недопустим (ожидается 1N, 2N, 3N или N:1).")
            continue
        try:
            number = int(value)
        except (TypeError, ValueError):
            errors.append(f"{key}: значение {value!r} не является целым числом.")
            continue
        if number <= 0:
            errors.append(f"{key}: значение должно быть больше нуля.")
        if number > TIMING_BY_KEY[key].max_value:
            errors.append(f"{key}: значение {number} выглядит нереалистичным.")
    for required in ("tCL", "tRCD", "tRP", "tRAS"):
        if required not in timings:
            errors.append(f"Отсутствует обязательный первичный тайминг {required}.")
    def n(key: str) -> int | None:
        try:
            return int(timings[key])
        except (KeyError, TypeError, ValueError):
            return None

    rcd, rtp, tras = n("tRCD"), n("tRTP"), n("tRAS")
    if rtp is not None and rcd is not None and tras is not None and tras < rcd + rtp:
        errors.append(f"tRAS={tras} меньше tRCD+tRTP={rcd + rtp}: нарушена структурная зависимость.")
    trc, trp = n("tRC"), n("tRP")
    if trc is not None and trp is not None and tras is not None and trc < tras + trp:
        errors.append(f"tRC={trc} меньше tRAS+tRP={tras + trp}.")
    rrds, rrdl, tfaw = n("tRRD_S"), n("tRRD_L"), n("tFAW")
    if rrds is not None and tfaw is not None and tfaw < 4 * rrds:
        errors.append(f"tFAW={tfaw} меньше 4×tRRD_S={4 * rrds}.")
    if rrds is not None and rrdl is not None and rrdl < rrds:
        errors.append(f"tRRD_L={rrdl} меньше tRRD_S={rrds}.")
    wtrs, wtrl = n("tWTR_S"), n("tWTR_L")
    if wtrs is not None and wtrl is not None and wtrl < wtrs:
        errors.append(f"tWTR_L={wtrl} меньше tWTR_S={wtrs}.")
    refi = n("tREFI")
    if refi is not None and refi > 65535:
        errors.append("tREFI не может превышать 65535 (предел поля контроллера).")
    cl = n("tCL")
    if cl is not None and cl > 100:
        errors.append("tCL выглядит нереалистичным (>100).")
    return errors
