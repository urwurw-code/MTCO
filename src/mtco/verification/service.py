"""Saved-plan verification against a live memory snapshot.

The module is deliberately independent from the GUI, profile storage and live
readers: it only interprets a :class:`TimingPlan` (or its dictionary payload)
and a :class:`LiveMemorySnapshot`.  Missing live readings are reported as
``unavailable`` and are never counted as mismatches.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any

from mtco.core.models import HardwareSnapshot, LiveMemorySnapshot, TimingPlan, utc_now
from mtco.timing_engine.definitions import TIMING_BY_KEY

# Row statuses.
STATUS_MATCH = "match"
STATUS_MISMATCH = "mismatch"
STATUS_UNAVAILABLE = "unavailable"
STATUS_NOT_SUPPORTED = "not_supported"

# Overall result statuses.
RESULT_MATCH = "match"
RESULT_PARTIAL = "partial"
RESULT_DIFFERENT = "different"
RESULT_UNAVAILABLE = "unavailable"

# Keys used for rows that are not plain timing keys.  CommandRate is both a
# timing key and a controller field, so it keeps its canonical timing key.
FREQUENCY_KEY = "frequency_mts"
GEAR_KEY = "gear"
COMMAND_RATE_KEY = "CommandRate"

_PLACEHOLDERS = frozenset(
    {"", "-", "—", "–", "n/a", "na", "none", "null", "unknown", "unavailable"}
)

_SPECIAL_LABELS: dict[str, tuple[str, str]] = {
    FREQUENCY_KEY: ("Эффективная частота (MT/s)", "Effective frequency (MT/s)"),
    GEAR_KEY: ("Режим Gear", "Gear mode"),
    COMMAND_RATE_KEY: ("Command Rate (задержка команды)", "Command Rate (1N/2N)"),
}

_ROW_STATUS_LABELS: dict[str, dict[str, str]] = {
    "ru": {
        STATUS_MATCH: "совпадает",
        STATUS_MISMATCH: "расхождение",
        STATUS_UNAVAILABLE: "нет данных",
        STATUS_NOT_SUPPORTED: "не поддерживается",
    },
    "en": {
        STATUS_MATCH: "match",
        STATUS_MISMATCH: "mismatch",
        STATUS_UNAVAILABLE: "unavailable",
        STATUS_NOT_SUPPORTED: "not supported",
    },
}

_RESULT_STATUS_LABELS: dict[str, dict[str, str]] = {
    "ru": {
        RESULT_MATCH: "Совпадает",
        RESULT_PARTIAL: "Частичное совпадение",
        RESULT_DIFFERENT: "Отличается",
        RESULT_UNAVAILABLE: "Недоступно для сравнения",
    },
    "en": {
        RESULT_MATCH: "Match",
        RESULT_PARTIAL: "Partial match",
        RESULT_DIFFERENT: "Different",
        RESULT_UNAVAILABLE: "Unavailable for comparison",
    },
}

_UNAVAILABLE_NOTE_RU = (
    "Live-значение отсутствует, не прочитано или не имеет достоверного источника."
)
_UNAVAILABLE_NOTE_EN = (
    "No live value: it is missing, was not read, or has no trustworthy source."
)


@dataclass(slots=True)
class VerificationRow:
    """One compared parameter: a timing, frequency, Gear mode or Command Rate."""

    key: str
    label_ru: str
    label_en: str
    planned: Any
    actual: Any
    status: str
    note_ru: str = ""
    note_en: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class VerificationResult:
    """Outcome of comparing a saved plan with a live snapshot."""

    rows: list[VerificationRow]
    status: str
    match_count: int
    mismatch_count: int
    unavailable_count: int
    frequency_plan: int | None
    frequency_live: int | None
    generated_at: str
    profile_name: str = ""
    notes_ru: list[str] = field(default_factory=list)
    notes_en: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rows": [row.to_dict() for row in self.rows],
            "status": self.status,
            "match_count": self.match_count,
            "mismatch_count": self.mismatch_count,
            "unavailable_count": self.unavailable_count,
            "frequency_plan": self.frequency_plan,
            "frequency_live": self.frequency_live,
            "generated_at": self.generated_at,
            "profile_name": self.profile_name,
            "notes_ru": list(self.notes_ru),
            "notes_en": list(self.notes_en),
        }

    def summary(self, language: str = "ru") -> str:
        """Return a compact one-line summary in Russian or English."""

        lang = _language(language)
        label = _RESULT_STATUS_LABELS[lang].get(self.status, self.status)
        frequency = ""
        if self.frequency_plan is not None or self.frequency_live is not None:
            if lang == "ru":
                frequency = (
                    f"; частота: план {_format_value(self.frequency_plan)} / "
                    f"Live {_format_value(self.frequency_live)} MT/s"
                )
            else:
                frequency = (
                    f"; frequency: plan {_format_value(self.frequency_plan)} / "
                    f"live {_format_value(self.frequency_live)} MT/s"
                )
        if lang == "ru":
            return (
                f"{label}: совпало {self.match_count}, расхождений {self.mismatch_count}, "
                f"недоступно {self.unavailable_count}{frequency}"
            )
        return (
            f"{label}: {self.match_count} matched, {self.mismatch_count} mismatched, "
            f"{self.unavailable_count} unavailable{frequency}"
        )

    def as_text(self, language: str = "ru") -> str:
        """Render the full result as a human-readable multiline report."""

        lang = _language(language)
        label = _RESULT_STATUS_LABELS[lang].get(self.status, self.status)
        row_labels = _ROW_STATUS_LABELS[lang]
        plan_word = "план" if lang == "ru" else "plan"
        live_word = "Live" if lang == "ru" else "live"
        lines: list[str] = []
        if lang == "ru":
            lines.append("Сверка плана с Live-таймингами")
            if self.profile_name:
                lines.append(f"Профиль: {self.profile_name}")
            lines.append(f"Итог: {label}")
            lines.append(
                f"Частота: план {_format_value(self.frequency_plan)} MT/s · "
                f"Live {_format_value(self.frequency_live)} MT/s"
            )
            lines.append(
                f"Совпало: {self.match_count} · Расхождений: {self.mismatch_count} · "
                f"Недоступно: {self.unavailable_count}"
            )
        else:
            lines.append("Saved plan vs live timings")
            if self.profile_name:
                lines.append(f"Profile: {self.profile_name}")
            lines.append(f"Result: {label}")
            lines.append(
                f"Frequency: plan {_format_value(self.frequency_plan)} MT/s · "
                f"live {_format_value(self.frequency_live)} MT/s"
            )
            lines.append(
                f"Matched: {self.match_count} · Mismatched: {self.mismatch_count} · "
                f"Unavailable: {self.unavailable_count}"
            )
        if self.rows:
            lines.append("")
            for row in self.rows:
                label_text = row.label_ru if lang == "ru" else row.label_en
                note = (row.note_ru if lang == "ru" else row.note_en) or (
                    row.note_en if lang == "ru" else row.note_ru
                )
                lines.append(
                    f"[{row_labels.get(row.status, row.status)}] {label_text} ({row.key}): "
                    f"{plan_word} {_format_value(row.planned)} · "
                    f"{live_word} {_format_value(row.actual)}"
                )
                if note:
                    lines.append(f"    {note}")
        notes = self.notes_ru if lang == "ru" else self.notes_en
        if not notes:
            notes = self.notes_en if lang == "ru" else self.notes_ru
        if notes:
            lines.append("")
            lines.append("Заметки:" if lang == "ru" else "Notes:")
            lines.extend(f"• {note}" for note in notes)
        return "\n".join(lines)


def _language(language: str | None) -> str:
    return "en" if str(language or "").strip().lower().startswith("en") else "ru"


def _format_value(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, str):
        return value.strip() or "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        text = value.strip().casefold()
        return text in _PLACEHOLDERS or text.startswith("unavailable")
    return False


def _has_source(source: Any) -> bool:
    """Return True when *source* names a real source rather than a placeholder."""

    if source is None:
        return False
    text = str(source).strip().casefold()
    return text not in _PLACEHOLDERS and not text.startswith("unavailable")


def _to_number(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        raw: Any = value
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
    else:
        return None
    try:
        return raw if isinstance(raw, Decimal) else Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return None


def _plain_value(value: Any) -> Any:
    """Make plan/live values safe for ``to_dict`` (plain, JSON-friendly types)."""

    if isinstance(value, Decimal):
        if value.is_finite() and value == value.to_integral_value():
            return int(value)
        if value.is_finite():
            return float(value)
        return str(value)
    if isinstance(value, Enum):
        return value.value
    return value


def _coerce_int(value: Any) -> int | None:
    number = _to_number(value)
    if number is None or not number.is_finite():
        return None
    try:
        if number != number.to_integral_value():
            return None
        return int(number)
    except (InvalidOperation, ValueError, OverflowError):
        return None


def _positive_int(value: Any) -> int | None:
    number = _coerce_int(value)
    return number if number is not None and number > 0 else None


def _normalise_text(value: Any) -> str:
    """Casefold and remove all whitespace (for case/space-insensitive strings)."""

    return "".join(str(value).split()).casefold()


def _values_match(planned: Any, actual: Any) -> bool:
    planned_number = _to_number(planned)
    actual_number = _to_number(actual)
    if planned_number is not None and actual_number is not None:
        return planned_number == actual_number
    return _normalise_text(planned) == _normalise_text(actual)


_GEAR_RATIO_SUFFIX = re.compile(r"\([^)]*\)")


def _normalise_gear(value: Any) -> str:
    """Normalise ``Gear 2 (1:2)``, ``Gear 2``, ``G2`` and ``2`` to ``gear2``."""

    text = _normalise_text(_GEAR_RATIO_SUFFIX.sub(" ", str(value)))
    match = re.fullmatch(r"(?:gear|g)?([0-9]+)", text)
    if match:
        return f"gear{int(match.group(1))}"
    return text


def _normalise_command_rate(value: Any) -> str:
    text = _normalise_text(value)
    if re.fullmatch(r"[0-9]+n", text):
        return text[:-1]
    return text


def _command_rates_match(planned: Any, actual: Any) -> bool:
    return _values_match(
        _normalise_command_rate(planned), _normalise_command_rate(actual)
    )


def _labels_for(key: str) -> tuple[str, str]:
    if key in _SPECIAL_LABELS:
        return _SPECIAL_LABELS[key]
    spec = TIMING_BY_KEY.get(key)
    if spec is not None:
        return spec.label_ru, spec.label_en
    return key, key


def _make_row(
    key: str,
    planned: Any,
    actual: Any,
    status: str,
    note_ru: str = "",
    note_en: str = "",
) -> VerificationRow:
    label_ru, label_en = _labels_for(key)
    return VerificationRow(
        key=key,
        label_ru=label_ru,
        label_en=label_en,
        planned=_plain_value(planned),
        actual=_plain_value(actual),
        status=status,
        note_ru=note_ru,
        note_en=note_en,
    )


def _unavailable_row(key: str, planned: Any) -> VerificationRow:
    return _make_row(
        key,
        planned,
        None,
        STATUS_UNAVAILABLE,
        note_ru=_UNAVAILABLE_NOTE_RU,
        note_en=_UNAVAILABLE_NOTE_EN,
    )


def _plan_payload(plan: TimingPlan | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(plan, TimingPlan):
        return plan.to_dict()
    if isinstance(plan, Mapping):
        return dict(plan)
    raise TypeError("plan must be a TimingPlan or a mapping")


def _plan_timings(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return timing entries in plan order.

    The canonical plan shape is ``{"timings": {...}}``.  A flat dictionary
    (``{"tCL": 30, ...}``) is accepted as well, but only for known timing keys;
    unrelated fields such as warnings, notes, risk or validation are ignored.
    """

    result: dict[str, Any] = {}
    nested = payload.get("timings")
    if isinstance(nested, Mapping):
        for key, value in nested.items():
            if isinstance(key, str):
                result[key] = value
    for key, value in payload.items():
        if isinstance(key, str) and key in TIMING_BY_KEY and key not in result:
            result[key] = value
    return result


def _is_usable_timing(entry: Any) -> bool:
    """A live timing is usable only with a non-None value and a real source."""

    value = getattr(entry, "value", None)
    return (
        value is not None
        and not _is_missing(value)
        and _has_source(getattr(entry, "source", ""))
    )


def _find_live_timing(live: Any, key: str) -> Any | None:
    """Find the first usable live reading for *key*, preferring ``live.timings``."""

    candidates = [
        item
        for item in (getattr(live, "timings", None) or ())
        if getattr(item, "key", None) == key
    ]
    for item in candidates:
        if _is_usable_timing(item):
            return item
    lookup = getattr(live, "timing", None)
    if callable(lookup):
        item = lookup(key)
        if item is not None and _is_usable_timing(item):
            return item
    return candidates[0] if candidates else None


def _live_command_rate(live: Any, clock: Any) -> Any:
    """Return the live Command Rate from the controller field or timing list."""

    from_clock = getattr(clock, "command_rate", None)
    if not _is_missing(from_clock):
        return from_clock
    entry = _find_live_timing(live, COMMAND_RATE_KEY)
    if entry is not None and _is_usable_timing(entry):
        return entry.value
    return None


def _notes_for(live: Any) -> tuple[list[str], list[str]]:
    notes_ru = [
        "Сверяются сохранённый план и текущий Live-снимок: статус «совпадает» означает "
        "только равенство записанных значений в момент чтения.",
    ]
    notes_en = [
        "The saved plan is compared with the current live snapshot: 'match' only means "
        "the recorded values were equal at read time.",
    ]

    adapter = getattr(live, "adapter", None)
    source = getattr(live, "adapter_source", None)
    ru_parts: list[str] = []
    en_parts: list[str] = []
    if not _is_missing(adapter):
        adapter_text = str(adapter).strip()
        ru_parts.append(f"адаптер «{adapter_text}»")
        en_parts.append(f"adapter '{adapter_text}'")
    if _has_source(source):
        source_text = str(source).strip()
        ru_parts.append(f"источник «{source_text}»")
        en_parts.append(f"source '{source_text}'")
    if ru_parts:
        notes_ru.append("Live-снимок: " + ", ".join(ru_parts) + ".")
        notes_en.append("Live snapshot: " + ", ".join(en_parts) + ".")

    notes_ru.extend(
        [
            "Полнота и точность Live-значений зависят от адаптера, платформы и прав доступа; "
            "SMBIOS сообщает частоту из прошивки, а тайминги обычно доступны только через "
            "аппаратный адаптер.",
            "Совпадение не доказывает стабильность: даже при полном совпадении нужны "
            "стресс-тест и проверка ошибок после перезагрузки.",
        ]
    )
    notes_en.extend(
        [
            "Completeness and accuracy of live values depend on the adapter, platform and "
            "access rights; SMBIOS reports the firmware frequency, while timings are usually "
            "available only through a hardware adapter.",
            "A match does not prove stability: even a full match needs a stress test and "
            "error checks after reboot.",
        ]
    )
    return notes_ru, notes_en


def compare_plan_to_live(
    plan: TimingPlan | Mapping[str, Any],
    live: LiveMemorySnapshot,
    hardware: HardwareSnapshot | None = None,
    language: str = "ru",
) -> VerificationResult:
    """Compare a saved timing plan with a live memory snapshot.

    ``plan`` may be a :class:`TimingPlan` or a plain dictionary with the same
    shape (for example the saved profile payload).  Compared parameters are the
    effective frequency, Gear mode, Command Rate and every numeric/string entry
    of the plan's timings.  A plan entry without a trustworthy live reading is
    reported as ``unavailable``; live-only entries are not added.

    ``hardware`` is accepted for call-site compatibility and future context, but
    the comparison itself only uses the plan and the live snapshot.
    ``language`` is accepted for callers that pass a UI language; rows and
    notes always carry both Russian and English variants.
    """

    payload = _plan_payload(plan)
    rows: list[VerificationRow] = []
    clock = getattr(live, "clock", None)

    if isinstance(plan, TimingPlan):
        profile_name = str(plan.name or "").strip()
    else:
        profile_name = str(payload.get("profile_name") or payload.get("name") or "").strip()

    # Effective frequency: exact integer comparison, 0/absent is not a value.
    frequency_plan = _positive_int(payload.get("frequency_mts"))
    frequency_live = _positive_int(getattr(clock, "effective_mts", None))
    if frequency_plan is not None:
        if frequency_live is None:
            rows.append(_unavailable_row(FREQUENCY_KEY, frequency_plan))
        else:
            rows.append(
                _make_row(
                    FREQUENCY_KEY,
                    frequency_plan,
                    frequency_live,
                    STATUS_MATCH if frequency_plan == frequency_live else STATUS_MISMATCH,
                )
            )

    # Gear mode: an empty plan value means "not planned", so no row is added;
    # missing live Gear is unavailable rather than a mismatch.
    planned_gear = payload.get("gear")
    if not _is_missing(planned_gear):
        actual_gear = getattr(clock, "gear", None)
        if _is_missing(actual_gear):
            rows.append(_unavailable_row(GEAR_KEY, planned_gear))
        else:
            matched = _normalise_gear(planned_gear) == _normalise_gear(actual_gear)
            note_ru = ""
            note_en = ""
            if matched and _normalise_text(planned_gear) != _normalise_text(actual_gear):
                note_ru = (
                    "Gear совпал после нормализации: регистр, пробелы и суффикс отношения "
                    "(например, «(1:2)») не учитываются."
                )
                note_en = (
                    "Gear matched after normalisation: case, whitespace and the ratio suffix "
                    "(for example, '(1:2)') are ignored."
                )
            rows.append(
                _make_row(
                    GEAR_KEY,
                    planned_gear,
                    actual_gear,
                    STATUS_MATCH if matched else STATUS_MISMATCH,
                    note_ru,
                    note_en,
                )
            )

    for key, planned in _plan_timings(payload).items():
        if isinstance(planned, bool) or not isinstance(
            planned, (int, float, str, Decimal)
        ):
            continue
        if _is_missing(planned):
            continue

        if key == COMMAND_RATE_KEY:
            actual = _live_command_rate(live, clock)
            if _is_missing(actual):
                rows.append(_unavailable_row(key, planned))
                continue
            matched = _command_rates_match(planned, actual)
            note_ru = ""
            note_en = ""
            if matched and _normalise_text(planned) != _normalise_text(actual):
                note_ru = (
                    "Command Rate совпал после нормализации: регистр, пробелы и суффикс «N» "
                    "не учитывались."
                )
                note_en = (
                    "Command Rate matched after normalisation: case, whitespace and an "
                    "optional trailing 'N' are ignored."
                )
            rows.append(
                _make_row(
                    key,
                    planned,
                    actual,
                    STATUS_MATCH if matched else STATUS_MISMATCH,
                    note_ru,
                    note_en,
                )
            )
            continue

        entry = _find_live_timing(live, key)
        if entry is None or not _is_usable_timing(entry):
            rows.append(_unavailable_row(key, planned))
            continue
        actual = entry.value
        rows.append(
            _make_row(
                key,
                planned,
                actual,
                STATUS_MATCH if _values_match(planned, actual) else STATUS_MISMATCH,
            )
        )

    match_count = sum(1 for row in rows if row.status == STATUS_MATCH)
    mismatch_count = sum(1 for row in rows if row.status == STATUS_MISMATCH)
    unavailable_count = sum(1 for row in rows if row.status == STATUS_UNAVAILABLE)

    if match_count + mismatch_count == 0:
        status = RESULT_UNAVAILABLE
    elif mismatch_count == 0:
        status = RESULT_MATCH
    elif match_count == 0:
        status = RESULT_DIFFERENT
    else:
        status = RESULT_PARTIAL

    notes_ru, notes_en = _notes_for(live)
    return VerificationResult(
        rows=rows,
        status=status,
        match_count=match_count,
        mismatch_count=mismatch_count,
        unavailable_count=unavailable_count,
        frequency_plan=frequency_plan,
        frequency_live=frequency_live,
        generated_at=utc_now(),
        profile_name=profile_name,
        notes_ru=notes_ru,
        notes_en=notes_en,
    )
