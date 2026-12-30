"""Tests for saved-plan vs live-snapshot verification."""

from __future__ import annotations

from typing import Any

from mtco.core.models import (
    HardwareSnapshot,
    LiveMemorySnapshot,
    MemoryClockInfo,
    TimingPlan,
    TimingReadValue,
)
from mtco.timing_engine.definitions import TIMING_BY_KEY
from mtco.verification import VerificationResult, VerificationRow, compare_plan_to_live

_SOURCE = "Test adapter: synthetic register read"


def _timing(key: str, value: Any, *, source: str | None = None) -> TimingReadValue:
    if source is None:
        source = _SOURCE if value is not None else "Unavailable"
    spec = TIMING_BY_KEY.get(key)
    return TimingReadValue(
        key=key,
        label=spec.label_en if spec else key,
        group=spec.group.value if spec else "Primary",
        value=value,
        source=source,
    )


def _live(
    *,
    frequency: int | None = 6000,
    gear: str = "Gear 2 (1:2)",
    command_rate: str = "1N",
    timings: list[TimingReadValue] | None = None,
) -> LiveMemorySnapshot:
    return LiveMemorySnapshot(
        clock=MemoryClockInfo(
            effective_mts=frequency,
            gear=gear,
            command_rate=command_rate,
        ),
        timings=list(timings or []),
        adapter="test",
        adapter_source=_SOURCE,
        driver_available=True,
    )


def _plan(
    timings: dict[str, Any] | None = None,
    *,
    frequency: int = 6000,
    gear: str = "Gear 2 (1:2)",
    name: str = "DDR5-6000 test plan",
) -> TimingPlan:
    return TimingPlan(
        name=name,
        frequency_mts=frequency,
        gear=gear,
        timings=dict(timings or {}),
    )


def _by_key(result: VerificationResult) -> dict[str, VerificationRow]:
    return {row.key: row for row in result.rows}


def test_full_match_and_serialisation() -> None:
    timings = {
        "tCL": 30,
        "tRCD": 30,
        "tRP": 30,
        "tRAS": 60,
        "CommandRate": "1N",
        "tRC": 90,
    }
    live = _live(
        frequency=6000,
        gear="Gear 2 (1:2)",
        command_rate="1N",
        timings=[
            _timing(key, value)
            for key, value in timings.items()
            if key != "CommandRate"
        ],
    )
    result = compare_plan_to_live(_plan(timings), live)

    assert isinstance(result, VerificationResult)
    assert result.status == "match"
    assert result.match_count == len(timings) + 2  # frequency + Gear
    assert result.mismatch_count == 0
    assert result.unavailable_count == 0
    assert result.frequency_plan == 6000
    assert result.frequency_live == 6000
    assert result.profile_name == "DDR5-6000 test plan"
    assert result.generated_at

    assert [row.key for row in result.rows[:2]] == ["frequency_mts", "gear"]
    assert all(isinstance(row, VerificationRow) for row in result.rows)
    assert all(row.status == "match" for row in result.rows)
    rows = _by_key(result)
    assert rows["tCL"].planned == 30
    assert rows["tCL"].actual == 30
    assert rows["tCL"].label_ru == TIMING_BY_KEY["tCL"].label_ru
    assert rows["tCL"].label_en == TIMING_BY_KEY["tCL"].label_en
    assert rows["CommandRate"].label_ru == "Command Rate (задержка команды)"
    assert rows["CommandRate"].label_en == "Command Rate (1N/2N)"
    assert rows["frequency_mts"].label_ru.startswith("Эффективная частота")
    assert rows["gear"].label_ru == "Режим Gear"

    payload = result.to_dict()
    assert payload["status"] == "match"
    assert payload["match_count"] == result.match_count
    assert [item["key"] for item in payload["rows"]] == [
        row.key for row in result.rows
    ]
    assert payload["rows"][1]["label_ru"] == "Режим Gear"
    assert payload["frequency_plan"] == 6000
    assert payload["frequency_live"] == 6000
    assert payload["notes_ru"] and payload["notes_en"]

    ru_text = result.as_text("ru")
    en_text = result.as_text("en")
    assert "Совпало:" in ru_text
    assert "tCL" in ru_text
    assert "Совпадение не доказывает стабильность" in ru_text
    assert "Matched:" in en_text
    assert "tCL" in en_text
    assert "does not prove stability" in en_text
    assert "совпало 8" in result.summary("ru")
    assert "8 matched" in result.summary("en")
    assert any("не доказывает стабильность" in note for note in result.notes_ru)
    assert any("SMBIOS" in note for note in result.notes_en)


def test_single_timing_mismatch_is_different() -> None:
    plan = _plan({"tCL": 30}, frequency=0, gear="", name="")
    live = _live(
        frequency=None,
        gear="",
        command_rate="",
        timings=[_timing("tCL", 32)],
    )
    result = compare_plan_to_live(plan, live)

    assert result.status == "different"
    assert result.match_count == 0
    assert result.mismatch_count == 1
    assert result.unavailable_count == 0
    assert result.frequency_plan is None
    assert result.frequency_live is None
    assert [(row.key, row.status) for row in result.rows] == [("tCL", "mismatch")]
    row = result.rows[0]
    assert row.planned == 30
    assert row.actual == 32
    assert row.label_ru == TIMING_BY_KEY["tCL"].label_ru
    assert row.note_ru == "" and row.note_en == ""


def test_missing_live_values_are_unavailable_not_mismatches() -> None:
    plan = _plan(
        {"tCL": 30, "tRCD": 30, "tRP": 30, "tRAS": 60, "tRFC": 500},
        gear="Gear 2",
    )
    live = _live(
        frequency=6000,
        gear="",
        command_rate="Unavailable",
        timings=[
            _timing("tCL", 30),
            _timing("tRCD", None),
            # tRP has no live entry at all.
            _timing("tRAS", 60, source="Unavailable"),
            _timing("tRFC", 510),
        ],
    )
    result = compare_plan_to_live(plan, live)
    rows = _by_key(result)

    assert result.status == "partial"
    assert rows["tCL"].status == "match"
    assert rows["tRFC"].status == "mismatch"
    for key in ("tRCD", "tRP", "tRAS", "gear"):
        assert rows[key].status == "unavailable"
        assert rows[key].actual is None
        assert rows[key].note_ru and rows[key].note_en
    assert rows["tRCD"].planned == 30
    assert rows["gear"].planned == "Gear 2"
    assert result.match_count == 2  # frequency + tCL
    assert result.mismatch_count == 1
    assert result.unavailable_count == 4

    # With no trustworthy live value at all, the overall result is unavailable
    # even though the plan has values.
    empty = compare_plan_to_live(
        _plan({"tCL": 30, "tRCD": 30}), LiveMemorySnapshot()
    )
    assert empty.status == "unavailable"
    assert empty.match_count == 0
    assert empty.mismatch_count == 0
    assert empty.unavailable_count == 4  # frequency, gear, tCL, tRCD
    assert empty.frequency_plan == 6000
    assert empty.frequency_live is None
    assert all(row.status == "unavailable" for row in empty.rows)


def test_partial_match_reports_both_counts() -> None:
    plan = _plan({"tCL": 30, "tRCD": 30, "tRP": 30, "tRAS": 60})
    live = _live(
        frequency=6000,
        gear="Gear 2 (1:2)",
        command_rate="1N",
        timings=[
            _timing("tCL", 30),
            _timing("tRCD", 32),
            _timing("tRP", 30),
            _timing("tRAS", 60),
        ],
    )
    result = compare_plan_to_live(plan, live)

    assert result.status == "partial"
    assert result.match_count == 5  # frequency, gear, tCL, tRP, tRAS
    assert result.mismatch_count == 1
    assert result.unavailable_count == 0
    rows = _by_key(result)
    assert rows["tRCD"].status == "mismatch"
    assert rows["tRCD"].planned == 30
    assert rows["tRCD"].actual == 32
    assert all(
        rows[key].status == "match"
        for key in ("frequency_mts", "gear", "tCL", "tRP", "tRAS")
    )
    assert "частичное совпадение" in result.summary("ru").lower()
    assert "[расхождение]" in result.as_text("ru")
    assert "[mismatch]" in result.as_text("en")


def test_gear_and_command_rate_normalisation() -> None:
    plan = _plan({"tCL": 30, "CommandRate": "2N"}, gear="Gear 2 (1:2)")
    live = _live(
        frequency=6000,
        gear="Gear 2",
        command_rate=" 2n ",
        timings=[_timing("tCL", 30)],
    )
    result = compare_plan_to_live(plan, live)

    assert result.status == "match"
    rows = _by_key(result)
    assert rows["gear"].status == "match"
    assert rows["gear"].planned == "Gear 2 (1:2)"
    assert rows["gear"].actual == "Gear 2"
    assert rows["gear"].note_ru and rows["gear"].note_en
    assert rows["CommandRate"].status == "match"
    assert rows["CommandRate"].planned == "2N"
    assert rows["CommandRate"].actual == " 2n "
    assert result.match_count == 4  # frequency, gear, tCL, CommandRate

    # Command Rate may also come from live.timing("CommandRate").
    timing_live = _live(
        frequency=6000,
        gear="Gear 2",
        command_rate="Unavailable",
        timings=[_timing("tCL", 30), _timing("CommandRate", "2N")],
    )
    timing_result = compare_plan_to_live(plan, timing_live)
    assert _by_key(timing_result)["CommandRate"].status == "match"
    assert timing_result.status == "match"

    # Gear 2 vs Gear 4 and 2N vs 1N are real mismatches.
    other_live = _live(
        frequency=6000,
        gear="Gear 4 (1:4)",
        command_rate="1N",
        timings=[_timing("tCL", 30)],
    )
    other = compare_plan_to_live(plan, other_live)
    other_rows = _by_key(other)
    assert other_rows["gear"].status == "mismatch"
    assert other_rows["CommandRate"].status == "mismatch"
    assert other.status == "partial"
    assert other.match_count == 2 and other.mismatch_count == 2


def test_dict_plan_and_non_timing_fields_are_ignored() -> None:
    plan = _plan(
        {
            "tCL": 30,
            "tRCD": 30,
            "tRP": 30,
            "tRAS": 60,
            "CommandRate": "1N",
            "tCustom": 7,
        },
        gear="Gear 2 (1:2)",
    )
    live = _live(
        timings=[
            _timing("tCL", 30),
            _timing("tRCD", 30),
            _timing("tRP", 30),
            _timing("tRAS", 60),
            _timing("tCustom", 7),
            _timing("tRFC", 500),  # Live-only: must not become a row.
        ],
    )
    payload = plan.to_dict()
    payload.update(
        {
            "name": "Dict copy",
            "profile_name": "Dict copy",
            "warnings": ["a warning"],
            "notes": ["a note"],
            "risk": "high",
            "risk_score": 99,
            "validation": ["a validation issue"],
            "stability_advice": "run a stress test",
        }
    )
    from_object = compare_plan_to_live(plan, live, HardwareSnapshot(), language="en")
    from_dict = compare_plan_to_live(payload, live)

    assert from_object.status == "match"
    assert from_dict.status == "match"
    assert [
        (row.key, row.status, row.planned, row.actual) for row in from_dict.rows
    ] == [
        (row.key, row.status, row.planned, row.actual) for row in from_object.rows
    ]
    assert from_dict.match_count == len(plan.timings) + 2
    assert from_dict.mismatch_count == 0
    assert from_dict.unavailable_count == 0
    assert from_dict.profile_name == "Dict copy"
    rows = _by_key(from_dict)
    assert "tRFC" not in rows
    for key in (
        "warnings",
        "notes",
        "risk",
        "risk_score",
        "validation",
        "stability_advice",
    ):
        assert key not in rows
    assert rows["tCustom"].label_ru == "tCustom"
    assert rows["tCustom"].label_en == "tCustom"

    # A flat dictionary is accepted too; non-timing fields are still ignored.
    flat = {
        "frequency_mts": 6000,
        "gear": "Gear 2",
        "tCL": 30,
        "warnings": ["a warning"],
        "notes": ["a note"],
        "risk": "low",
        "validation": [],
    }
    flat_live = _live(
        frequency=6000,
        gear="Gear 2",
        timings=[_timing("tCL", 30)],
    )
    flat_result = compare_plan_to_live(flat, flat_live)
    assert flat_result.status == "match"
    assert [row.key for row in flat_result.rows] == [
        "frequency_mts",
        "gear",
        "tCL",
    ]
