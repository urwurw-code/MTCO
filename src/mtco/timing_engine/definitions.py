"""Canonical timing names, applicability, labels and help texts."""

from __future__ import annotations

from dataclasses import dataclass

from mtco.core.models import MemoryType, TimingGroup

ALL = (MemoryType.DDR3, MemoryType.DDR4, MemoryType.DDR5)
DDR4_5 = (MemoryType.DDR4, MemoryType.DDR5)
DDR3_4 = (MemoryType.DDR3, MemoryType.DDR4)


@dataclass(frozen=True)
class TimingSpec:
    key: str
    group: TimingGroup
    label_en: str
    label_ru: str
    help_ru: str
    help_en: str
    applies_to: tuple[MemoryType, ...]
    kind: str = "cycles"  # cycles | command_rate
    higher_is_better: bool = False
    max_value: int = 100_000

    def applies(self, memory_type: MemoryType | str) -> bool:
        return MemoryType.parse(memory_type) in self.applies_to


def _s(key: str, group: TimingGroup, label: str, help_ru: str, help_en: str, applies: tuple[MemoryType, ...] = ALL, **kwargs) -> TimingSpec:
    return TimingSpec(key=key, group=group, label_en=label, label_ru=label, help_ru=help_ru, help_en=help_en, applies_to=applies, **kwargs)


PRIMARY = TimingGroup.PRIMARY
SECONDARY = TimingGroup.SECONDARY
TERTIARY = TimingGroup.TERTIARY

TIMING_SPECS: tuple[TimingSpec, ...] = (
    _s("tCL", PRIMARY, "tCL", "CAS Latency — задержка от команды чтения до первых данных, в тактах памяти. Меньше — лучше для задержки, но требует стабильности чипов и напряжения.", "CAS Latency: delay from READ to first data in memory clocks. Lower is better for latency but needs stable ICs and voltage."),
    _s("tRCD", PRIMARY, "tRCD", "RAS-to-CAS Delay — от активации строки до команды чтения/записи. Слишком малое значение даёт ошибки; зависит от чипов и напряжения.", "RAS-to-CAS Delay: from row activation to a read/write command. Too low causes errors; depends on ICs and voltage."),
    _s("tRP", PRIMARY, "tRP", "Row Precharge — время закрытия строки перед активацией следующей. Меньше — лучше для случайного доступа.", "Row Precharge: time to close a row before activating another. Lower is better for random access."),
    _s("tRAS", PRIMARY, "tRAS", "Active-to-Precharge Delay — минимальное время строки в открытом состоянии. Обычно должно быть не меньше tRCD + tRTP.", "Active-to-Precharge Delay: minimum time a row stays open. It should normally be at least tRCD + tRTP."),
    _s("CommandRate", PRIMARY, "Command Rate", "Задержка между выбором чипа и командой: 1N быстрее, 2N стабильнее. На 4 модулях и при большом числе рангов 2N часто надёжнее.", "Chip-select to command delay: 1N is faster, 2N is safer. With four DIMMs or many ranks, 2N is often more reliable.", kind="command_rate"),

    _s("tRC", SECONDARY, "tRC", "Row Cycle Time — полный цикл активации и восстановления банка. Обычно tRC ≥ tRAS + tRP.", "Row Cycle Time: full activate-to-activate cycle of a bank. Usually tRC ≥ tRAS + tRP."),
    _s("tRFC", SECONDARY, "tRFC", "Refresh Cycle Time — время одного обычного refresh. Зависит от плотности DRAM (JEDEC-класс); уменьшение ниже спецификации опасно для данных.", "Refresh Cycle Time: duration of a normal refresh. Depends on DRAM density (JEDEC class); going below the specification risks data."),
    _s("tRFC2", SECONDARY, "tRFC2", "Refresh Cycle Time для 2× Fine Granularity Refresh (FGR). Применимо к DDR4/DDR5.", "Refresh Cycle Time for 2× Fine Granularity Refresh. Applies to DDR4/DDR5.", DDR4_5),
    _s("tRFCsb", SECONDARY, "tRFCsb", "Same-Bank Refresh Cycle Time — восстановление после refresh одного банка DDR5. Для DDR4/DDR3 параметр не применяется.", "Same-Bank Refresh Cycle Time: recovery after a DDR5 per-bank refresh. Not applicable to DDR4/DDR3.", (MemoryType.DDR5,)),
    _s("tREFI", SECONDARY, "tREFI", "Refresh Interval — сколько тактов между refresh. Больше — быстрее в среднем, но выше риск ошибок при нагреве; крайние значения требуют охлаждения и проверки.", "Refresh Interval: clocks between refreshes. Higher is faster on average but riskier when hot; aggressive values need cooling and validation.", higher_is_better=True),
    _s("tRRD_S", SECONDARY, "tRRD_S", "Активация в другой группе банков (DDR4/DDR5). В DDR3 показывается как единственный tRRD.", "Activate-to-activate delay to a different bank group (DDR4/DDR5). In DDR3 shown as the single tRRD."),
    _s("tRRD_L", SECONDARY, "tRRD_L", "Активация в той же группе банков. Обычно не меньше tRRD_S. Не применяется к DDR3.", "Activate-to-activate delay within the same bank group. Usually ≥ tRRD_S. Not applicable to DDR3.", DDR4_5),
    _s("tFAW", SECONDARY, "tFAW", "Four Activate Window — минимальное окно для четырёх активаций. Обычно не меньше 4 × tRRD_S.", "Four Activate Window: minimum window for four activates. Usually at least 4 × tRRD_S."),
    _s("tWTR_S", SECONDARY, "tWTR_S", "Write-to-Read в другой группе банков. В DDR3 показывается как единственный tWTR.", "Write-to-Read delay to a different bank group. In DDR3 shown as the single tWTR."),
    _s("tWTR_L", SECONDARY, "tWTR_L", "Write-to-Read в той же группе банков. Не применяется к DDR3.", "Write-to-Read delay within the same bank group. Not applicable to DDR3.", DDR4_5),
    _s("tWR", SECONDARY, "tWR", "Write Recovery — от конца записи до precharge. Определяется чипами и плотностью DRAM.", "Write Recovery: from the end of a write to precharge. Set by the DRAM ICs and density."),
    _s("tRTP", SECONDARY, "tRTP", "Read-to-Precharge — минимальная задержка от чтения до закрытия строки.", "Read-to-Precharge: minimum delay from a read to closing the row."),

    _s("tRDRD_SCL", TERTIARY, "tRDRD_SCL", "Read-to-Read, same bank group (AMD-обозначение SCL; Intel: tRDRD_sg). Влияет на поток последовательных чтений.", "Read-to-Read, same bank group (AMD name SCL; Intel: tRDRD_sg). Affects streams of consecutive reads.", DDR4_5),
    _s("tRDRD_SC", TERTIARY, "tRDRD_SC", "Read-to-Read, different bank group, same rank (Intel: tRDRD_dg).", "Read-to-Read, different bank group, same rank (Intel: tRDRD_dg).", DDR4_5),
    _s("tRDRD_SD", TERTIARY, "tRDRD_SD", "Read-to-Read, different rank в том же канале (Intel: tRDRD_dr).", "Read-to-Read, different rank in the same channel (Intel: tRDRD_dr).", DDR4_5),
    _s("tRDRD_DD", TERTIARY, "tRDRD_DD", "Read-to-Read, different DIMM/предыдущая команда другого модуля (Intel: tRDRD_dd). Обычно важнее для 2DPC.", "Read-to-Read, different DIMM (Intel: tRDRD_dd). Matters more on 2DPC.", DDR4_5),
    _s("tWRWR_SCL", TERTIARY, "tWRWR_SCL", "Write-to-Write, same bank group (Intel: tWRWR_sg).", "Write-to-Write, same bank group (Intel: tWRWR_sg).", DDR4_5),
    _s("tWRWR_SC", TERTIARY, "tWRWR_SC", "Write-to-Write, different bank group, same rank (Intel: tWRWR_dg).", "Write-to-Write, different bank group, same rank (Intel: tWRWR_dg).", DDR4_5),
    _s("tWRWR_SD", TERTIARY, "tWRWR_SD", "Write-to-Write, different rank в одном канале (Intel: tWRWR_dr).", "Write-to-Write, different rank in one channel (Intel: tWRWR_dr).", DDR4_5),
    _s("tWRWR_DD", TERTIARY, "tWRWR_DD", "Write-to-Write, different DIMM (Intel: tWRWR_dd).", "Write-to-Write, different DIMM (Intel: tWRWR_dd).", DDR4_5),
    _s("tRDWR", TERTIARY, "tRDWR", "Read-to-Write turnaround — «штраф» при смене направления шины. Зависит от IMC и топологии; при 2DPC/dual-rank обычно больше.", "Read-to-Write turnaround: bus direction switch penalty. IMC/topology dependent; usually larger on 2DPC/dual-rank.", DDR4_5),
    _s("tWRRD", TERTIARY, "tWRRD", "Write-to-Read turnaround — задержка перед чтением после записи. Слишком малое значение часто вызывает ошибки.", "Write-to-Read turnaround: delay before a read after a write. Too low often causes errors.", DDR4_5),
    _s("tCKE", TERTIARY, "tCKE", "CKE minimum pulse width — минимальное время удержания сигнала CKE для входа/выхода из power-down. Не применяется к DDR5.", "CKE minimum pulse width: minimum CKE assertion for power-down entry/exit. Not applicable to DDR5.", DDR3_4),
    _s("tCCD_L", TERTIARY, "tCCD_L", "CAS-to-CAS в одной группе банков. Обычно больше tCCD_S; не применяется к DDR3.", "CAS-to-CAS delay within the same bank group. Usually ≥ tCCD_S; not applicable to DDR3.", DDR4_5),
    _s("tCCD_S", TERTIARY, "tCCD", "CAS-to-CAS в разных группах банков (DDR4/DDR5) или единственный tCCD (DDR3).", "CAS-to-CAS delay to a different bank group (DDR4/DDR5) or the single tCCD (DDR3)."),
)

TIMING_BY_KEY: dict[str, TimingSpec] = {spec.key: spec for spec in TIMING_SPECS}
GROUP_ORDER = (TimingGroup.PRIMARY, TimingGroup.SECONDARY, TimingGroup.TERTIARY)

PRIMARY_KEYS = ("tCL", "tRCD", "tRP", "tRAS", "CommandRate")
SECONDARY_KEYS = ("tRC", "tRFC", "tRFC2", "tRFCsb", "tREFI", "tRRD_S", "tRRD_L", "tFAW", "tWTR_S", "tWTR_L", "tWR", "tRTP")
TERTIARY_KEYS = (
    "tRDRD_SCL", "tRDRD_SC", "tRDRD_SD", "tRDRD_DD",
    "tWRWR_SCL", "tWRWR_SC", "tWRWR_SD", "tWRWR_DD",
    "tRDWR", "tWRRD", "tCKE", "tCCD_L", "tCCD_S",
)


def applicable_keys(memory_type: MemoryType | str, include_command_rate: bool = True) -> list[str]:
    mtype = MemoryType.parse(memory_type)
    result: list[str] = []
    for spec in TIMING_SPECS:
        if not spec.applies(mtype):
            continue
        if not include_command_rate and spec.kind == "command_rate":
            continue
        result.append(spec.key)
    return result


def keys_for_group(memory_type: MemoryType | str, group: TimingGroup) -> list[str]:
    mtype = MemoryType.parse(memory_type)
    return [spec.key for spec in TIMING_SPECS if spec.group is group and spec.applies(mtype)]
